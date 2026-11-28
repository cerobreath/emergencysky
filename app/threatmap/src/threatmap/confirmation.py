from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .geo import haversine_km

log = logging.getLogger(__name__)
REPO = Path(__file__).resolve().parents[4]
FIREPOINT_BIN = Path(os.environ.get("FIREPOINT_EO_BIN", REPO / "firepoint" / ".venv" / "bin" / "firepoint-eo"))
WORK_DIR = Path(os.environ.get("CONFIRMATION_DIR", REPO / "data" / "confirmations"))
S1_RADIUS_M = 2000
S3_HALF_BOX_DEG = 0.05
S3_HOURS_AFTER = 12
S1_CAP = 0.6
S3_CAP = 0.85
MIN_VALIDATED_AREA_M2 = 6400
COORD_ROUNDING_DEG = 0.05
REQUEST_FILE = "request.json"
RECHECK_STAGES = (("first_passes", 24 * 3600), ("final", 8 * 24 * 3600))
RECHECK_HORIZON_S = 14 * 24 * 3600


@dataclass
class Evidence:
    sensor: str
    observed_utc: str
    confidence: float
    detail: str


@dataclass
class Confirmation:
    event_utc: str
    area_label: str
    evidence: list[Evidence] = field(default_factory=list)
    status: str = "pending_review"

    @property
    def confidence(self) -> float:
        return 1 - math.prod(1 - e.confidence for e in self.evidence) if self.evidence else 0.0

    def card(self) -> str:
        if not self.evidence:
            return (f"🛰 {self.area_label}: супутникових ознак поки немає. "
                    f"Наступні прольоти Sentinel-1/3 перевіряються автоматично. Статус: на перевірці.")
        lines = [f"🛰 {self.area_label}: можлива зміна за супутниковими даними, впевненість {self.confidence:.2f}."]
        lines += [f"• {e.sensor}: {e.detail} ({e.observed_utc[:16].replace('T', ' ')} UTC)" for e in self.evidence]
        lines.append("Статус: на перевірці. Точна точка не публікується.")
        return "\n".join(lines)

    def event(self) -> dict:
        return {
            "specversion": "1.0",
            "type": "ua.chernihiv.confirmation.v1",
            "source": "threatmap/confirmation",
            "id": f"confirmation:{self.event_utc}:{self.area_label}",
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "data": {
                "event_utc": self.event_utc,
                "area": self.area_label,
                "status": self.status,
                "confidence_noisy_or": round(self.confidence, 3),
                "evidence": [e.__dict__ for e in self.evidence],
            },
        }


def coarse(value: float) -> float:
    return round(round(value / COORD_ROUNDING_DEG) * COORD_ROUNDING_DEG, 2)


def run_tool(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run([str(FIREPOINT_BIN), *args], capture_output=True, text=True, timeout=1800)


def s3_confidence(properties: dict) -> float:
    frp = float(properties.get("frp_mw") or 0)
    uncertainty = float(properties.get("frp_uncertainty_mw") or frp)
    return round(S3_CAP * max(0.2, 1 - min(1.0, uncertainty / max(frp, 1e-6))), 3)


def s1_confidence(properties: dict) -> float:
    agree = (properties.get("tracks_agree") or 0) / max(properties.get("tracks_total") or 1, 1)
    z = abs(properties.get("max_abs_z") or 0)
    small = float(properties.get("area_m2") or 0) < MIN_VALIDATED_AREA_M2
    confidence = S1_CAP * agree * (1 - math.exp(-max(z - 2, 0) / 1.5)) * (0.5 if small else 1.0)
    return round(max(0.05, confidence), 3)


def sentinel3_evidence(lat: float, lon: float, event: datetime, out: Path) -> list[Evidence]:
    bbox = f"{lon - S3_HALF_BOX_DEG},{lat - S3_HALF_BOX_DEG},{lon + S3_HALF_BOX_DEG},{lat + S3_HALF_BOX_DEG}"
    target = out / "s3_hotspots.geojson"
    result = run_tool(["fires", "--bbox", bbox, "--start", event.isoformat(),
                       "--end", (event + timedelta(hours=S3_HOURS_AFTER)).isoformat(), "--out", str(target)])
    if result.returncode != 0 or not target.exists():
        return []
    evidence = []
    for feature in json.loads(target.read_text()).get("features", []):
        p = feature["properties"]
        night = "ніч" if not p.get("is_day") else "день"
        evidence.append(Evidence("Sentinel-3 SLSTR", p["time"], s3_confidence(p),
                                 f"теплова аномалія {float(p.get('frp_mw') or 0):.1f} МВт, {night}"))
    return evidence


def sentinel1_evidence(lat: float, lon: float, event: datetime, out: Path) -> list[Evidence]:
    target = out / "s1"
    result = run_tool(["change", "--center", f"{lat},{lon}", "--radius-m", str(S1_RADIUS_M), "--method", "pwtt",
                       "--event", event.strftime("%Y-%m-%dT%H:%M:%S"), "--after-days", "7", "--out", str(target)])
    zones_path, manifest_path = target / "zones.geojson", target / "manifest.json"
    if result.returncode != 0 or not zones_path.exists():
        return []
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
    post = manifest.get("post_event_scenes") or []
    observed = post[0]["acquired"] if post else event.isoformat()
    evidence = []
    for feature in json.loads(zones_path.read_text()).get("features", []):
        p = feature["properties"]
        evidence.append(Evidence("Sentinel-1 PWTT", observed, s1_confidence(p),
                                 f"зміна відбиття {p.get('mean_db', 0):+.1f} дБ, {p.get('tracks_agree')}/{p.get('tracks_total')} орбіт"))
    return evidence


def confirm(lat: float, lon: float, event: datetime, area_label: str, sensors: tuple[str, ...] = ("s3", "s1")) -> Confirmation:
    out = cached_result_dir(lat, lon, event)
    out.mkdir(parents=True, exist_ok=True)
    (out / REQUEST_FILE).write_text(json.dumps({"event_utc": event.isoformat(), "area": area_label}, ensure_ascii=False))
    evidence = []
    if "s3" in sensors:
        evidence += sentinel3_evidence(lat, lon, event, out)
    if "s1" in sensors:
        evidence += sentinel1_evidence(lat, lon, event, out)
    return Confirmation(event.isoformat(), area_label, evidence)


def fake_confirm(lat: float, lon: float, event: datetime, area_label: str) -> Confirmation:
    return Confirmation(event.isoformat(), area_label)


S1_PU_ESTIMATE = 150
DEFAULT_DAILY_RUNS = 2
DEFAULT_DAILY_PU = 500


def budget_path() -> Path:
    return WORK_DIR / "budget.json"


def load_budget(day: str) -> dict:
    path = budget_path()
    data = json.loads(path.read_text()) if path.exists() else {}
    return data.get(day, {"runs": 0, "pu": 0})


def save_budget(day: str, spent: dict) -> None:
    path = budget_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(path.read_text()) if path.exists() else {}
    data[day] = spent
    path.write_text(json.dumps(data))


def cached_result_dir(lat: float, lon: float, event: datetime) -> Path:
    return WORK_DIR / f"{event:%Y%m%dT%H%M}_{coarse(lat)}_{coarse(lon)}"


def configured_sensors() -> tuple[tuple[str, ...], int]:
    if os.environ.get("CONFIRMATION_S1") == "1":
        return ("s3", "s1"), S1_PU_ESTIMATE
    return ("s3",), 0


def spend_budget(cost: int) -> bool:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    spent = load_budget(day)
    max_runs = int(os.environ.get("CONFIRMATION_MAX_REAL_PER_DAY", DEFAULT_DAILY_RUNS))
    max_pu = int(os.environ.get("CONFIRMATION_MAX_PU_PER_DAY", DEFAULT_DAILY_PU))
    if spent["runs"] >= max_runs or spent["pu"] + cost > max_pu:
        return False
    save_budget(day, {"runs": spent["runs"] + 1, "pu": spent["pu"] + cost})
    return True


def guarded_confirm(lat: float, lon: float, event: datetime, area_label: str) -> Confirmation:
    sensors, cost = configured_sensors()
    already_cached = (cached_result_dir(lat, lon, event) / ("s1" if "s1" in sensors else "s3_hotspots.geojson")).exists()
    if already_cached:
        return confirm(lat, lon, event, area_label, sensors)
    if not spend_budget(cost):
        return fake_confirm(lat, lon, event, area_label)
    return confirm(lat, lon, event, area_label, sensors)


def budgeted_confirm(lat: float, lon: float, event: datetime, area_label: str) -> Confirmation | None:
    sensors, cost = configured_sensors()
    if not spend_budget(cost):
        return None
    return confirm(lat, lon, event, area_label, sensors)


def real_runs_enabled() -> bool:
    return os.environ.get("CONFIRMATION_RUNNER") == "real"


def default_runner():
    return guarded_confirm if real_runs_enabled() else fake_confirm


def due_rechecks(data: dict, age_s: float) -> list[str]:
    done = set(data.get("rechecks", []))
    return [stage for stage, min_age in RECHECK_STAGES if age_s >= min_age and stage not in done]


def merged_evidence(new: list[Evidence], old: list[dict]) -> list[Evidence]:
    seen = {(e.sensor, e.observed_utc, e.detail) for e in new}
    kept = [Evidence(**item) for item in old if (item["sensor"], item["observed_utc"], item["detail"]) not in seen]
    return [*new, *kept]


class ConfirmationJobs:
    def __init__(self, delivery, runner=None):
        self.delivery = delivery
        self.store = delivery.store
        self.runner = runner or default_runner()
        self.tasks: dict[tuple[str, str], asyncio.Task] = {}
        self.completed: set[tuple[str, str]] = set()

    def enqueue(self, explosion, gazetteer) -> None:
        area, _ = gazetteer.resolve("Чернігів")
        if area is None or area.latlon is None:
            return
        event = datetime.fromtimestamp(explosion.ts, timezone.utc)
        key = (event.isoformat(), area.name)
        if key in self.tasks or key in self.completed:
            return
        recipients = self.recipients(explosion, area.latlon)
        self.tasks[key] = asyncio.create_task(self._run(key, event, area, recipients))

    def recipients(self, explosion, center) -> list[tuple[int, int | None]]:
        if explosion.alert_track_id is not None:
            return [(row["chat_id"], row["message_id"]) for row in self.store.q(
                "SELECT d.chat_id,d.message_id FROM subscriber_deliveries d "
                "JOIN bot_users u ON u.chat_id=d.chat_id WHERE u.active=1 AND d.track_id=? "
                "AND d.warned_ts BETWEEN ? AND ?",
                explosion.alert_track_id, explosion.ts - 30 * 60, explosion.ts,
            )]
        return [(user.chat_id, None) for user in self.delivery.users.subscribers()
                if haversine_km(center, (user.latitude, user.longitude)) <= 15]

    async def _run(self, key, event, area, recipients) -> None:
        try:
            cached = self.store.confirmation(*key)
            if cached is None:
                result = await asyncio.to_thread(self.runner, *area.latlon, event, area.name)
                self.store.save_confirmation(result.event())
            else:
                data = cached["data"]
                result = Confirmation(data["event_utc"], data["area"],
                                      [Evidence(**item) for item in data["evidence"]], data["status"])
            for chat, reply in recipients:
                async def deliver(chat=chat, reply=reply, result=result):
                    user = self.delivery.users.get(chat)
                    if user is not None and user.active:
                        await self.delivery.sender.send(result.card(), reply_to=reply, silent=True, chat=chat)

                self.delivery.queue.put(("confirmation", *key, chat), chat, math.inf, 3, deliver, revision=True)
            self.completed.add(key)
        except Exception as error:
            log.error("confirmation failed (%s)", type(error).__name__)
        finally:
            self.tasks.pop(key, None)

    async def wait(self) -> None:
        while self.tasks:
            await asyncio.gather(*list(self.tasks.values()))

    async def recheck_with_later_passes(self, gazetteer, now: float, runner=None) -> int:
        runner = runner or (budgeted_confirm if real_runs_enabled() else None)
        if runner is None:
            return 0
        checked = 0
        for row in self.store.q("SELECT event_utc,area,event FROM confirmation_events ORDER BY event_utc"):
            event = datetime.fromisoformat(row["event_utc"])
            age = now - event.timestamp()
            stored = json.loads(row["event"])["data"]
            stages = due_rechecks(stored, age)
            if age > RECHECK_HORIZON_S or not stages:
                continue
            place, _ = gazetteer.resolve(row["area"])
            if place is None or place.latlon is None:
                continue
            result = await asyncio.to_thread(runner, *place.latlon, event, row["area"])
            if result is None:
                break
            result.evidence = merged_evidence(result.evidence, stored.get("evidence", []))
            refreshed = result.event()
            refreshed["data"]["rechecks"] = sorted({*stored.get("rechecks", []), *stages})
            self.store.save_confirmation(refreshed)
            checked += 1
        return checked
