from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import is_city_chat
from .geo import dist_to_city_km
from .models import ExplosionStatus, ParseResult, PlaceRole, TargetStatus

GROUP_WINDOW_S = 5 * 60
EVIDENCE_WINDOW_S = 60 * 60
ALERT_LINK_WINDOW_S = 30 * 60
_CITY_TEXT = re.compile(r"(Черніг\w*|в місті|у місті|по місту|міста\b|над містом|околиц\w* Черніг)", re.I)
_ELSEWHERE = re.compile(r"(Києв|Київ|Ніжин|Прилук|Новгород|Н-С|Шостк|Конотоп|Бахмач|Сум|Харків|Львів|Брянськ|Курськ)", re.I)
KYIV = ZoneInfo("Europe/Kyiv")


@dataclass
class ExplosionEvent:
    id: int
    ts: int
    status: ExplosionStatus = ExplosionStatus.UNCLEAR
    hedged: bool = True
    msg_keys: list[str] = field(default_factory=list)
    alert_track_id: int | None = None
    with_warning: bool = False
    chat_msg_id: int | None = None
    updated_ts: int = 0

    def text(self) -> str:
        t = datetime.fromtimestamp(self.ts, KYIV).strftime("%H:%M")
        what = {
            ExplosionStatus.UNCLEAR: "вибух у місті",
            ExplosionStatus.SHOT_DOWN: "збиття над містом",
            ExplosionStatus.HIT: "влучання в місті",
        }[self.status]
        if self.status != ExplosionStatus.UNCLEAR and self.hedged:
            what += " (попередньо)"
        tail = "" if self.with_warning else " · без попередження"
        return f"💥 {t} — {what}{tail}"


def is_city_related(pr: ParseResult) -> bool:
    if pr.by_llm:
        return pr.explosion_where == "city"
    text = pr.msg.text
    if is_city_chat(pr.msg.source):
        return not _ELSEWHERE.search(text)
    for t in pr.targets:
        for p in t.places:
            if p.lat is not None and p.lon is not None and p.role in (PlaceRole.AT, PlaceRole.VIA) and dist_to_city_km((p.lat, p.lon)) <= 15:
                return True
    return bool(_CITY_TEXT.search(text)) and not _ELSEWHERE.search(text)


class ExplosionTracker:
    def __init__(self, start_id: int = 1):
        self.events: list[ExplosionEvent] = []
        self._next = start_id

    def _recent(self, now: int, window: int) -> ExplosionEvent | None:
        for e in reversed(self.events):
            if now - e.ts <= window:
                return e
        return None

    def update(self, pr: ParseResult, last_alert: tuple[int, int] | None) -> ExplosionEvent | None:
        now = pr.msg.ts
        status_evidence = None
        if pr.explosion in (ExplosionStatus.HIT, ExplosionStatus.SHOT_DOWN):
            status_evidence = pr.explosion
        elif any(t.status == TargetStatus.SHOT_DOWN for t in pr.targets):
            status_evidence = ExplosionStatus.SHOT_DOWN
        elif any(t.status == TargetStatus.HIT for t in pr.targets):
            status_evidence = ExplosionStatus.HIT

        city = is_city_related(pr)
        if pr.explosion is not None and city:
            ev = self._recent(now, GROUP_WINDOW_S)
            if ev is None:
                ev = ExplosionEvent(id=self._next, ts=now, updated_ts=now)
                self._next += 1
                if last_alert and 0 <= now - last_alert[0] <= ALERT_LINK_WINDOW_S:
                    ev.alert_track_id, ev.with_warning = last_alert[1], True
                self.events.append(ev)
                ev.msg_keys.append(pr.msg.key)
                if status_evidence:
                    ev.status, ev.hedged = status_evidence, pr.hedge
                return ev
            ev.msg_keys.append(pr.msg.key)
            if status_evidence and self._upgrade(ev, status_evidence, pr.hedge):
                ev.updated_ts = now
                return ev
            return None
        if status_evidence and (city or pr.msg.reply_to):
            ev = self._recent(now, EVIDENCE_WINDOW_S)
            if ev and self._upgrade(ev, status_evidence, pr.hedge):
                ev.msg_keys.append(pr.msg.key)
                ev.updated_ts = now
                return ev
        return None

    @staticmethod
    def _upgrade(ev: ExplosionEvent, status: ExplosionStatus, hedged: bool) -> bool:
        if ev.status == ExplosionStatus.UNCLEAR:
            ev.status, ev.hedged = status, hedged
            return True
        if ev.status == status and ev.hedged and not hedged:
            ev.hedged = False
            return True
        if ev.status == ExplosionStatus.SHOT_DOWN and status == ExplosionStatus.HIT and (ev.hedged or not hedged):
            ev.status, ev.hedged = status, hedged
            return True
        return False
