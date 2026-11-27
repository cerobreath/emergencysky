from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .config import CITY_NAME, NEAR_RING_KM
from .geo import dist_to_city_km, heading_to_city
from .models import TargetStatus, Valued
from .taxonomy import Taxonomy, default_taxonomy
from .tracker import Track, eta_minutes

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


def alert_text(track: Track, tax: Taxonomy | None = None) -> str:
    tax = tax or default_taxonomy()
    eta = eta_minutes(track)
    eta_s = f"≈{max(1, round(eta.value))} мин" if eta.known else "≈? мин"
    return f"🔴 {type_short_ru(track, tax)} на Чернигов, {eta_s}"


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
        t.alerted = True
        self.last_alert_ts = now
        return Decision(now, t.id, True, "threat", f, alert_text(t, self.tax))

    def threat_ids(self, tracks: list[Track], now: int) -> set[int]:
        return {t.id for t in tracks if not t.closed and (
            t.alerted or any(now - ts <= 600 for ts in t.city_threat_sources.values()))}

    def policy_dict(self) -> dict:
        return asdict(self.p)
