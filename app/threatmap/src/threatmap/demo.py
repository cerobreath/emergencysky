from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .bot import RecordingSender, SilentSender, TelegramBot
from .config import DEFAULT_EXPORTS, ROOT
from .confirmation import fake_confirm, guarded_confirm
from .delivery import DeliveryQueue, RateLimiter
from .feed import ZoneFeed, serve
from .pipeline import Pipeline
from .risk import KYIV
from .sources.export import load_exports
from .store import Store
from .targeting import TargetedDelivery
from .users import Users


def parse_subscriber(value: str) -> tuple[float, float, str]:
    try:
        latitude_text, longitude_text, tier = value.split(",")
        latitude, longitude = float(latitude_text), float(longitude_text)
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
    confirmations: list[dict]


async def replay(start: str, end: str, speed: float = 10, fake_subscribers=(), exports: Path | None = None,
                 store: Store | None = None, sender=None, clock=time.monotonic, sleep=asyncio.sleep,
                 on_delivery=None, confirmation: str = "fake", confirmation_runner=None, feed=None) -> DemoResult:
    if not math.isfinite(speed) or speed <= 0:
        raise ValueError("demo speed must be finite and positive")
    if confirmation not in ("fake", "real"):
        raise ValueError("confirmation must be fake or real")
    first, last = kyiv_timestamp(start), kyiv_timestamp(end)
    if last <= first:
        raise ValueError("demo end must be after start")
    exports = Path(exports or DEFAULT_EXPORTS)
    available = load_exports(exports)
    if not available:
        raise ValueError(f"no Telegram exports found in {exports}")
    messages = [message for message in available if first <= message.ts <= last]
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
    runner = confirmation_runner or (fake_confirm if confirmation == "fake" else guarded_confirm)
    delivery = TargetedDelivery(users, sender, queue=queue, confirmation_runner=runner,
                                online_tiles=isinstance(sender, TelegramBot), feed=feed)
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
        if confirmation == "fake":
            await delivery.confirmations.wait()
        await queue.drain()
        store.commit()
        if tick == last:
            break
        tick = min(last, tick + 1)
    await delivery.confirmations.wait()
    await queue.drain()
    confirmations = [json.loads(row["event"]) for row in store.q("SELECT event FROM confirmation_events")]
    return DemoResult(len(messages), sender, store, pipeline, confirmations)


def cmd_demo(options) -> int:
    token = os.environ.get("BOT_TOKEN")
    if token and options.fake_subscriber:
        raise ValueError("fake subscribers require an offline demo with BOT_TOKEN unset")
    database = options.db or (os.environ.get("DB_PATH", str(ROOT / "var/threatmap.sqlite3")) if token else ":memory:")
    store = Store(database)
    labels: dict[int, int] = {}

    def show(action, chat, text):
        labels.setdefault(chat, len(labels) + 1)
        print(f"[subscriber {labels[chat]} · {action}]\n{text}\n", flush=True)

    feed = ZoneFeed() if options.feed_port is not None else None
    server = serve(feed, options.feed_host, options.feed_port) if feed is not None else None

    async def run():
        sender = TelegramBot(token, "0") if token else RecordingSender(on_delivery=show)
        try:
            return await replay(options.start, options.end, options.speed, options.fake_subscriber,
                                Path(options.exports), store, sender, confirmation=options.confirmation, feed=feed)
        finally:
            if isinstance(sender, TelegramBot):
                await sender.close()

    try:
        result = asyncio.run(run())
        if isinstance(result.sender, RecordingSender):
            png = next((message["png"] for message in reversed(result.sender.sent)
                        if message.get("chat") is not None and "png" in message), None)
            if png is not None:
                output = ROOT / "var/demo-alert.png"
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(png)
                print(f"Demo warning map: {output} ({len(png):,} bytes).")
        deliveries = store.q("SELECT COUNT(*) AS n, COALESCE(SUM(revision - 1), 0) AS edits FROM subscriber_deliveries")[0]
        for event in result.confirmations:
            print(f"[confirmation event]\n{json.dumps(event, ensure_ascii=False)}")
        print(f"Demo: {result.messages} source messages; {deliveries['n']} warnings; {deliveries['edits']} edits; "
              f"{len(result.confirmations)} confirmations.")
        return 0
    finally:
        if server is not None:
            server.shutdown()
        store.db.close()
