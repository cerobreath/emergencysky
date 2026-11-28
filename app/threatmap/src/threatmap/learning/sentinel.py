from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..confirmation import REQUEST_FILE, s1_confidence, s3_confidence

S3_FRP = "sentinel3_frp"
S1_PWTT = "sentinel1_pwtt"
RUN_DIR_NAME = re.compile(r"(\d{8}T\d{4})_-?[\d.]+_-?[\d.]+")


@dataclass(frozen=True)
class Detection:
    source: str
    observed_ts: int
    latitude: float
    longitude: float
    confidence: float
    event_ts: int | None = None

    @property
    def identity(self) -> tuple:
        return self.source, self.observed_ts, round(self.latitude, 4), round(self.longitude, 4)


def utc_timestamp(value: str) -> int:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int((parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp())


def confirmation_event_ts(folder: Path) -> int | None:
    request = folder / REQUEST_FILE
    if request.is_file():
        return utc_timestamp(json.loads(request.read_text(encoding="utf-8"))["event_utc"])
    match = RUN_DIR_NAME.fullmatch(folder.name)
    if match:
        return int(datetime.strptime(match[1], "%Y%m%dT%H%M").replace(tzinfo=timezone.utc).timestamp())
    return None


def is_sentinel3_frp(properties: dict) -> bool:
    sensor = " ".join(str(properties.get(key, "")) for key in ("product", "satellite", "instrument", "sensor"))
    return "SL_2_FRP" in sensor or "sentinel-3" in sensor.lower()


def polygon_centre(geometry: dict) -> tuple[float, float] | None:
    if geometry.get("type") == "Polygon":
        rings = [geometry["coordinates"][0]]
    elif geometry.get("type") == "MultiPolygon":
        rings = [polygon[0] for polygon in geometry["coordinates"]]
    else:
        return None
    vertices = [vertex for ring in rings for vertex in ring[:-1]]
    if not vertices:
        return None
    return (sum(vertex[1] for vertex in vertices) / len(vertices),
            sum(vertex[0] for vertex in vertices) / len(vertices))


def sentinel3_detections(path: Path, event_ts: int | None) -> list[Detection]:
    detections = []
    for feature in json.loads(path.read_text(encoding="utf-8")).get("features", []):
        properties, geometry = feature.get("properties") or {}, feature.get("geometry") or {}
        moment = properties.get("time") or properties.get("datetime")
        if not is_sentinel3_frp(properties) or not moment or geometry.get("type") != "Point":
            continue
        lon, lat = geometry["coordinates"][:2]
        detections.append(Detection(S3_FRP, utc_timestamp(moment), lat, lon, s3_confidence(properties), event_ts))
    return detections


def sentinel1_detections(path: Path, event_ts: int) -> list[Detection]:
    manifest_path = path.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    post = manifest.get("post_event_scenes") or []
    if not post:
        return []
    observed = utc_timestamp(post[0]["acquired"])
    detections = []
    for feature in json.loads(path.read_text(encoding="utf-8")).get("features", []):
        centre = polygon_centre(feature.get("geometry") or {})
        if centre is None:
            continue
        detections.append(Detection(S1_PWTT, observed, *centre, s1_confidence(feature.get("properties") or {}), event_ts))
    return detections


def read_detections(directories) -> tuple[list[Detection], dict]:
    found: dict[tuple, Detection] = {}
    files = []
    for directory in map(Path, directories):
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.geojson")):
            if path.name == "zones.geojson":
                event_ts = confirmation_event_ts(path.parent.parent)
                detections = sentinel1_detections(path, event_ts) if event_ts is not None else []
            else:
                detections = sentinel3_detections(path, confirmation_event_ts(path.parent))
            if detections:
                files.append(str(path))
            for detection in detections:
                known = found.get(detection.identity)
                if known is None or (known.event_ts is None and detection.event_ts is not None):
                    found[detection.identity] = detection
    detections = sorted(found.values(), key=lambda d: (d.observed_ts, d.source, d.latitude, d.longitude))
    return detections, {
        "files": files,
        "detections": dict(Counter(d.source for d in detections)),
        "anchored_to_explosion": sum(d.event_ts is not None for d in detections),
    }
