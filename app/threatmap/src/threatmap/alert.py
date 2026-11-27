from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import CITY_NAME, NEAR_RING_KM
from .geo import dist_to_city_km, heading_to_city
from .models import TargetStatus, Valued
from .taxonomy import Taxonomy, default_taxonomy
from .tracker import Track, eta_minutes
from .warning import WarningText, eta_range_minutes, warning_event

KYIV = ZoneInfo("Europe/Kyiv")
SOURCE_LINE = "за даними моніторингових каналів; не замінює офіційну тривогу"

_SHORT_RU_ID = {
    "jet_shahed": "Реактивный", "geran3": "Реактивный (Г-3)", "geran4": "Реактивный (Г-4)", "geran5": "Герань-5",
    "shahed": "Шахед", "banderol": "Бандероль", "kab": "КАБ", "gerbera": "Гербера", "parodiya": "Имитатор",
}
_SHORT_RU_CLS = {
    "strike_uav_piston": "Шахед", "strike_uav_jet": "Реактивный", "light_cruise_missile": "Бандероль",
    "ballistic": "Баллистика", "cruise_missile": "Крылатая ракета", "guided_bomb": "КАБ", "decoy": "Имитатор",
    "recon_uav": "Разведчик", "loitering_munition": "Ланцет",
}


@dataclass
class AlertPolicy:
    candidate_km: float = 40.0
    near_km: float = NEAR_RING_KM
    max_eta_min: float = 8.0
    min_confidence: float = 0.55
    require_second_source_far: bool = True
    second_source_window_s: int = 5 * 60
    global_cooldown_s: int = 8 * 60
    heading_to_city: bool = False


@dataclass
class Decision:
    ts: int
    track_id: int
    send: bool
    reason: str
    features: dict = field(default_factory=dict)
    text: str | None = None


def type_short_ru(track: Track, tax: Taxonomy) -> str:
    ids = track.type_candidates
    if not ids:
        return "?"
    names = []
    for i in ids:
        n = _SHORT_RU_ID.get(i) or _SHORT_RU_CLS.get(tax.cls(i) or "", None)
        if n and n not in names:
            names.append(n)
    if not names:
        return "?"
    return " или ".join(names[:2])


def type_short_uk(track: Track, tax: Taxonomy) -> str:
    names = list(dict.fromkeys(tax.types[type_id].name_uk for type_id in track.type_candidates if type_id in tax.types))
    return " або ".join(names[:2]) if names else "Повітряна ціль"


def _caption(lines: list[str]) -> str:
    tail = "\n".join(lines[-2:])
    budget = 2048 - len(("\n" + tail).encode("utf-16-le"))
    body = "\n".join(lines[:-2]).encode("utf-16-le")[:budget].decode("utf-16-le", errors="ignore")
    return body + "\n" + tail


def alert_text(track: Track, tax: Taxonomy | None = None, *, now: int | None = None,
               user_location: str | None = None, revision: int = 1) -> str:
    tax = tax or default_taxonomy()
    timestamp = track.updated_ts if now is None else now
    eta = eta_range_minutes(track)
    eta_s = f"~{eta[0]}–{eta[1]} хв" if eta else "ETA невідомий"
    lines = [f"🔴 {type_short_uk(track, tax)} летить на Чернігів, {eta_s}. В укриття."]
    if user_location:
        location = " ".join(user_location.split())
        lines.append(f"Розташування відносно тебе: {location[:500]}")
    lines.extend([f"Видано: {datetime.fromtimestamp(timestamp, KYIV):%d.%m.%Y %H:%M:%S} (Київ)", SOURCE_LINE])
    event = warning_event(track, revision=revision, now=timestamp) if track.last else None
    return WarningText(_caption(lines), event)


def end_text(track: Track, reason: str | None = None, *, now: int | None = None) -> str:
    reasons = {
        TargetStatus.LOST: "втрачена з моніторингу", TargetStatus.SHOT_DOWN: "збита",
        TargetStatus.HIT: "завершила рух (за повідомленням про влучання)", TargetStatus.LEFT_AREA: "залишила зону",
    }
    reason = reason or reasons.get(track.status) or ("більше не відстежується (трек закрито)" if track.closed else None)
    if reason is None:
        raise ValueError("an end message requires a closed/lost track or an explicit reason")
    timestamp = track.updated_ts if now is None else now
    return _caption([
        f"✅ Загроза для Чернігова минула: ціль {' '.join(reason.split())[:500]}.",
        f"Видано: {datetime.fromtimestamp(timestamp, KYIV):%d.%m.%Y %H:%M:%S} (Київ)", SOURCE_LINE,
    ])


def address_alert_text(track: Track, risk, ellipse: dict, now: int, revision: int) -> WarningText:
    import math

    eta = [math.floor(risk.eta_minutes[0]), math.ceil(risk.eta_minutes[1])] if risk.eta_minutes else None
    eta_text = f"~{eta[0]}–{eta[1]} хв" if eta else "ETA невідомий"
    tier = {"high": "високий", "elevated": "підвищений", "low": "низький"}[risk.prior_tier]
    lines = [f"🔴 {type_short_uk(track, default_taxonomy())} летить у твій бік, {eta_text}. В укриття.",
             "Ти в розрахунковій зоні загрози для обраного місця.",
             f"Історичний ризик місцевості: {tier}."]
    if risk.people_in_zone is not None:
        people = int(math.floor(risk.people_in_zone / 100 + 0.5)) * 100
        lines.append(f"≈{people:,} людей у зоні".replace(",", " "))
    lines.extend([f"Видано: {datetime.fromtimestamp(now, KYIV):%d.%m.%Y %H:%M:%S} (Київ)", SOURCE_LINE])
    event = warning_event(track, revision=revision, now=now, msg_type="Alert" if revision == 1 else "Update",
                          ellipse=ellipse, eta=eta, area_description="Розрахункова зона загрози для обраного місця")
    return WarningText(_caption(lines), event)


def address_end_text(track: Track, now: int, reason: str) -> str:
    return _caption([
        f"✅ Оновлення загрози для обраного місця: {reason}.",
        "Це не скасування офіційної повітряної тривоги.",
        f"Видано: {datetime.fromtimestamp(now, KYIV):%d.%m.%Y %H:%M:%S} (Київ)", SOURCE_LINE,
    ])


class AlertEngine:
    def __init__(self, policy: AlertPolicy | None = None, tax: Taxonomy | None = None):
        self.p = policy or AlertPolicy()
        self.tax = tax or default_taxonomy()
        self.last_alert_ts: int | None = None

    def features(self, t: Track, now: int) -> dict:
        d = dist_to_city_km(t.last.latlon) if t.last else None
        heading = t.heading.value if t.heading.known else None
        head_city = heading_to_city(t.last.latlon, heading) if t.last else None
        recent_threat = {s for s, ts in t.city_threat_sources.items() if now - ts <= self.p.second_source_window_s}
        indep = {s for s in recent_threat if s != "citychat"}
        eta = eta_minutes(t)
        classes = sorted({self.tax.cls(x) or "?" for x in t.type_candidates})
        return {
            "dist_km": None if d is None else round(d, 1),
            "ring": None if d is None else ("city" if d <= 3 else "near" if d <= self.p.near_km else "mid" if d <= 40 else "far"),
            "heading": heading,
            "heading_to_city": head_city,
            "stated_to_city": CITY_NAME in t.stated_to,
            "explicit_threat_sources": sorted(recent_threat),
            "independent_threat_sources": len(indep),
            "eta_min": eta.value,
            "speed_kmh": t.speed.value,
            "speed_stated": t.speed_stated.value,
            "altitude": t.altitude.value,
            "type": t.type_candidates,
            "classes": classes,
            "status": t.status.value,
            "lost_near_city": t.status == TargetStatus.LOST and d is not None and d <= 25,
            "confidence": round(t.confidence(now), 2),
            "group_authors": len(t.group_authors),
            "sources": sorted(t.source_hits),
        }

    def evaluate(self, t: Track, now: int) -> Decision | None:
        if t.alerted or t.closed:
            return None
        f = self.features(t, now)
        if self.p.heading_to_city:
            if not f["stated_to_city"]:
                return Decision(now, t.id, False, "not_stated_to_city", f)
            if self.last_alert_ts is not None and now - self.last_alert_ts < self.p.global_cooldown_s:
                return Decision(now, t.id, False, "cooldown", f)
            return self._warn(t, now, f, "heading_to_city")
        explicit = bool(f["explicit_threat_sources"]) or f["stated_to_city"]
        d = f["dist_km"]
        candidate = explicit or (d is not None and d <= self.p.candidate_km)
        if not candidate:
            return None

        reasons_no = []
        approaching = len(t.points) >= 2 and dist_to_city_km(t.points[-1].latlon) < dist_to_city_km(t.points[-2].latlon) - 2
        f["approaching"] = approaching
        toward = explicit or f["heading_to_city"] is True or approaching
        if not toward:
            reasons_no.append("not_toward_city")
        in_near = f["ring"] in ("city", "near")
        eta_ok = f["eta_min"] is not None and f["eta_min"] <= self.p.max_eta_min
        if not (in_near or eta_ok or f["lost_near_city"]):
            reasons_no.append("too_far")
        if f["confidence"] < self.p.min_confidence:
            reasons_no.append("low_confidence")
        if not in_near and self.p.require_second_source_far:
            corroborated = f["independent_threat_sources"] >= 2 or f["group_authors"] >= 2
            if not corroborated:
                reasons_no.append("no_second_source")
        if self.last_alert_ts is not None and now - self.last_alert_ts < self.p.global_cooldown_s:
            reasons_no.append("cooldown")

        if reasons_no:
            return Decision(now, t.id, False, ",".join(reasons_no), f)
        return self._warn(t, now, f, "threat")

    def _warn(self, track: Track, now: int, features: dict, reason: str) -> Decision:
        text = alert_text(track, self.tax, now=now)
        track.alerted = True
        self.last_alert_ts = now
        return Decision(now, track.id, True, reason, features, text)

    def threat_ids(self, tracks: list[Track], now: int) -> set[int]:
        return {t.id for t in tracks if not t.closed and (
            t.alerted or any(now - ts <= 600 for ts in t.city_threat_sources.values()))}

    def policy_dict(self) -> dict:
        return asdict(self.p)


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys
    from pathlib import Path

    from .cli import main as legacy_main
    from .config import ROOT

    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] != "backtest":
        return legacy_main(args)
    parser = argparse.ArgumentParser(prog="threatmap backtest")
    parser.add_argument("--exports", default=str(ROOT / "kb" / "data-samples" / "exports"))
    parser.add_argument("--db", default=":memory:")
    parser.add_argument("--start", help="YYYY-MM-DD (Kyiv time)")
    parser.add_argument("--end", help="YYYY-MM-DD (Kyiv time)")
    parser.add_argument("--sources", help="comma-separated source keys")
    parser.add_argument("--explain", type=int, default=0)
    parser.add_argument("--llm-cache")
    parser.add_argument("--policy", choices=("heading_to_city", "placeholder"), default="placeholder")
    options = parser.parse_args(args[1:])

    from .backtest import explain_false, run_backtest

    score, pipe = run_backtest(
        options.exports, options.db, options.start, options.end,
        policy=AlertPolicy(heading_to_city=options.policy == "heading_to_city"),
        sources=options.sources.split(",") if options.sources else None,
        llm_cache=Path(options.llm_cache) if options.llm_cache else None,
    )
    print(score.summary())
    if options.explain:
        for line in explain_false(pipe, options.explain):
            print("  ", line)
    return 0
