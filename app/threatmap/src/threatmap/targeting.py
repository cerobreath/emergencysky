from __future__ import annotations

import asyncio
import copy
import io
import json
import math
import time

import h3
from PIL import Image, ImageDraw, ImageFont

from .alert import address_alert_text, address_end_text
from .animation import AnimationCache
from .bot import TelegramBot
from .confirmation import ConfirmationJobs
from .delivery import DeliveryQueue
from .models import TargetStatus
from .learning.online import record_shadow
from .learning.policy import policies
from .risk import PRIOR_ORDER, RiskModel, in_quiet_hours
from .warning import ellipse_polygon


def warning_map(track, subscriber, ellipse):
    polygon = ellipse_polygon(ellipse, 64)
    coordinates = [*polygon, [subscriber.latitude, subscriber.longitude], list(track.last.latlon)]
    lat0 = ellipse["latitude_deg"]
    points = [(lon * math.cos(math.radians(lat0)), lat) for lat, lon in coordinates]
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    bottom, top = min(y for _, y in points), max(y for _, y in points)
    scale = min(560 / max(right - left, 1e-6), 350 / max(top - bottom, 1e-6))

    def project(point):
        lat, lon = point
        return (320 + (lon * math.cos(math.radians(lat0)) - (left + right) / 2) * scale,
                245 - (lat - (bottom + top) / 2) * scale)

    image = Image.new("RGB", (640, 480), "#edf1ed")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 16)
    except OSError:
        font = ImageFont.load_default(size=16)
    for offset in range(40, 640, 40):
        draw.line((offset, 60, offset, 430), fill="#dce1dc")
    for offset in range(70, 430, 40):
        draw.line((30, offset, 610, offset), fill="#dce1dc")
    draw.polygon([project(point) for point in polygon], fill="#efc0b9", outline="#b32a23", width=3)
    for point, colour, label in ((track.last.latlon, "#b32a23", "Ціль"),
                                  ((subscriber.latitude, subscriber.longitude), "#175aaf", "Ти")):
        x, y = project(point)
        draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=colour, outline="white", width=2)
        draw.text((x + 10, y - 10), label, fill=colour, font=font)
    draw.text((24, 18), "Розрахункова зона загрози · схема", fill="#202c30", font=font)
    draw.text((580, 55), "Пн ↑", fill="#202c30", font=font)
    draw.text((24, 448), "Синій — твоє місце. Червоний — зона на 15 хв.", fill="#202c30", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class TargetedDelivery:
    def __init__(self, users, sender, model=None, queue=None, now=None, confirmation_runner=None):
        self.users, self.store, self.sender = users, users.store, sender
        self.model = model or RiskModel(store=self.store)
        self.queue = queue or DeliveryQueue(
            limiter=sender.limiter if isinstance(sender, TelegramBot) else None,
            transport_limited=isinstance(sender, TelegramBot),
        )
        self.now = now
        self.confirmations = ConfirmationJobs(self, confirmation_runner)
        self.animations = AnimationCache()

    def last_warning(self, now: int) -> tuple[int, int] | None:
        rows = self.store.q(
            "SELECT warned_ts,track_id FROM subscriber_deliveries WHERE warned_ts BETWEEN ? AND ? "
            "ORDER BY warned_ts DESC LIMIT 1", now - 30 * 60, now,
        )
        return (rows[0]["warned_ts"], rows[0]["track_id"]) if rows else None

    def update(self, tracks, now: int, send_alerts: bool = True):
        subscribers = self.users.subscribers()
        champion, challenger = policies(self.store)
        for track in tracks:
            ended = track.closed or track.status == TargetStatus.LOST or now - track.updated_ts >= 20 * 60
            ellipse = self.model.ellipse(track) if track.last else None
            people = self.model.people_in_zone(ellipse) if ellipse else None
            for subscriber in subscribers:
                key = (subscriber.chat_id, track.id)
                state = self.store.delivery(*key)
                if state and state["ended"]:
                    continue
                risk = self.model.evaluate(track, subscriber, now, ellipse, people, policy=champion)
                candidate = self.model.evaluate(track, subscriber, now, ellipse, people, policy=challenger)
                if not ended:
                    record_shadow(self.store, track, subscriber, now, ellipse, champion, challenger, risk, candidate,
                                  h3.latlng_to_cell(subscriber.latitude, subscriber.longitude, 7))
                if not send_alerts:
                    self.queue.cancel(key)
                    continue
                if in_quiet_hours(subscriber, now) and not risk.send:
                    self.queue.cancel(key)
                    continue
                reason = None
                if ended:
                    reason = "ціль втрачено або її відстеження завершено"
                elif not risk.inside_ellipse:
                    reason = "розрахункова зона більше не охоплює твоє місце"
                if reason and not state:
                    self.queue.cancel(key)
                    continue
                if not reason and not risk.send:
                    self.queue.cancel(key)
                    continue
                fingerprint = json.dumps([track.updated_ts, len(track.msg_keys), track.status.value,
                                          track.last.latlon if track.last else None,
                                          track.speed.value, track.speed_stated.value, track.heading.value,
                                          subscriber.latitude, subscriber.longitude, subscriber.sensitivity,
                                          risk.prior_tier, risk.eta_minutes, reason, champion.version,
                                          ellipse], separators=(",", ":"))
                if state and state["fingerprint"] == fingerprint:
                    continue
                snapshot = copy.deepcopy(track)

                async def deliver(track=snapshot, subscriber=subscriber, ellipse=ellipse, risk=risk,
                                  reason=reason, fingerprint=fingerprint, now=now):
                    await self._deliver(track, subscriber, ellipse, risk, reason, fingerprint, now)

                self.queue.put(key, subscriber.chat_id, risk.eta_minutes[1] if risk.eta_minutes else math.inf,
                               PRIOR_ORDER[risk.prior_tier], deliver, revision=bool(state))
        self.store.commit()

    async def _deliver(self, track, subscriber, ellipse, risk, reason, fingerprint, now):
        subscriber = self.users.get(subscriber.chat_id)
        if not subscriber or not subscriber.active:
            return
        timestamp = int(self.now()) if self.now else now
        champion, challenger = policies(self.store)
        risk = self.model.evaluate(track, subscriber, timestamp, ellipse, risk.people_in_zone, policy=champion)
        if not reason:
            candidate = self.model.evaluate(track, subscriber, timestamp, ellipse, risk.people_in_zone, policy=challenger)
            record_shadow(self.store, track, subscriber, timestamp, ellipse, champion, challenger, risk, candidate,
                          h3.latlng_to_cell(subscriber.latitude, subscriber.longitude, 7))
            self.store.commit()
        if in_quiet_hours(subscriber, timestamp) and not risk.send:
            return
        if not reason:
            if not risk.send:
                return
        state = self.store.delivery(subscriber.chat_id, track.id)
        if state and (state["ended"] or state["fingerprint"] == fingerprint):
            return
        revision = state["revision"] + 1 if state else 1
        if reason:
            if state is None:
                return
            text = address_end_text(track, timestamp, reason)
            success = await self.sender.edit_caption(state["message_id"], text, chat=subscriber.chat_id)
            message_id = state["message_id"] if success else None
        else:
            text = address_alert_text(track, risk, ellipse, timestamp, revision)
            animation = await self.animations.get(track, subscriber, ellipse, now)
            if animation is not None:
                if state:
                    success = await self.sender.edit_animation(state["message_id"], animation, caption=text,
                                                               chat=subscriber.chat_id)
                    message_id = state["message_id"] if success else None
                else:
                    message_id = await self.sender.send_animation(animation, caption=text, silent=False,
                                                                  chat=subscriber.chat_id)
            else:
                png = await asyncio.to_thread(warning_map, track, subscriber, ellipse)
                if state:
                    success = await self.sender.edit_photo(state["message_id"], png, caption=text, chat=subscriber.chat_id)
                    message_id = state["message_id"] if success else None
                else:
                    message_id = await self.sender.send_photo(png, caption=text, silent=False, chat=subscriber.chat_id)
        if message_id is not None:
            self.store.save_delivery(subscriber.chat_id, track.id, message_id, revision, bool(reason), fingerprint, timestamp)

    async def watch(self, tracker, send_alerts: bool = True):
        while True:
            self.update(list(tracker.tracks.values()), int(time.time()), send_alerts=send_alerts)
            await asyncio.sleep(5)
