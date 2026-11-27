from __future__ import annotations

import json
import math
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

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
        frp = float(p.get("frp_mw") or 0)
        uncertainty = float(p.get("frp_uncertainty_mw") or frp)
        confidence = S3_CAP * max(0.2, 1 - min(1.0, uncertainty / max(frp, 1e-6)))
        night = "ніч" if not p.get("is_day") else "день"
        evidence.append(Evidence("Sentinel-3 SLSTR", p["time"], round(confidence, 3), f"теплова аномалія {frp:.1f} МВт, {night}"))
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
        agree = (p.get("tracks_agree") or 0) / max(p.get("tracks_total") or 1, 1)
        z = abs(p.get("max_abs_z") or 0)
        small = float(p.get("area_m2") or 0) < MIN_VALIDATED_AREA_M2
        confidence = S1_CAP * agree * (1 - math.exp(-max(z - 2, 0) / 1.5)) * (0.5 if small else 1.0)
        evidence.append(Evidence("Sentinel-1 PWTT", observed, round(max(0.05, confidence), 3),
                                 f"зміна відбиття {p.get('mean_db', 0):+.1f} дБ, {p.get('tracks_agree')}/{p.get('tracks_total')} орбіт"))
    return evidence


def confirm(lat: float, lon: float, event: datetime, area_label: str, sensors: tuple[str, ...] = ("s3", "s1")) -> Confirmation:
    out = WORK_DIR / f"{event:%Y%m%dT%H%M}_{coarse(lat)}_{coarse(lon)}"
    out.mkdir(parents=True, exist_ok=True)
    evidence = []
    if "s3" in sensors:
        evidence += sentinel3_evidence(lat, lon, event, out)
    if "s1" in sensors:
        evidence += sentinel1_evidence(lat, lon, event, out)
    return Confirmation(event.isoformat(), area_label, evidence)
