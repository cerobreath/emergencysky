from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .alert import type_short
from .learning.policy import COST_LOSS
from .taxonomy import Taxonomy
from .tracker import Track
from .warning import HORIZON_MIN, track_speed_kmh

log = logging.getLogger(__name__)

SCHEMA = "emergencysky.zones.v1"
ZONES_PATH = "/v1/zones"
HEALTH_PATH = "/healthz"
APP_SENSITIVITIES = ("sensitive", "standard")
ELLIPSE_FIELDS = ("latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg")


def utc_iso(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat().replace("+00:00", "Z")


def finite_or_none(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def eta_scale(policy) -> dict[str, float]:
    return {sensitivity: policy.threshold(sensitivity) / COST_LOSS[sensitivity] for sensitivity in APP_SENSITIVITIES}


def zone(track: Track, ellipse: dict, tax: Taxonomy) -> dict:
    last = track.last
    assert last is not None
    latitude, longitude = last.latlon
    return {
        "warning_id": f"warning:{track.id}",
        "track_id": track.id,
        "updated_utc": utc_iso(track.updated_ts),
        "threat": type_short(track, tax),
        "position": {"latitude_deg": latitude, "longitude_deg": longitude},
        "speed_kmh": track_speed_kmh(track),
        "heading_deg": finite_or_none(track.heading.value),
        "ellipse": {name: float(ellipse[name]) for name in ELLIPSE_FIELDS},
        "horizon_min": HORIZON_MIN,
    }


class ZoneFeed:
    def __init__(self):
        self._lock = threading.Lock()
        self._body = b""
        self._etag = ""
        self.publish([], {}, 0)

    def publish(self, zones: list[dict], scale: dict[str, float], now: int) -> None:
        ordered = sorted(zones, key=lambda item: item["track_id"])
        content = {"eta_scale": scale, "zones": ordered}
        digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        document = {"schema": SCHEMA, "generated_utc": utc_iso(now), **content}
        body = json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode()
        with self._lock:
            self._body, self._etag = body, f'"{digest[:20]}"'

    def snapshot(self) -> tuple[bytes, str]:
        with self._lock:
            return self._body, self._etag

    def respond(self, path: str, if_none_match: str | None) -> tuple[int, dict[str, str], bytes]:
        route = path.split("?", 1)[0]
        if route == HEALTH_PATH:
            return 200, {"Content-Type": "text/plain; charset=utf-8"}, b"ok"
        if route != ZONES_PATH:
            return 404, {"Content-Type": "text/plain; charset=utf-8"}, b"not found"
        body, etag = self.snapshot()
        headers = {"ETag": etag, "Cache-Control": "no-cache"}
        if if_none_match is not None and etag in (tag.strip() for tag in if_none_match.split(",")):
            return 304, headers, b""
        return 200, {**headers, "Content-Type": "application/json; charset=utf-8"}, body


def serve(feed: ZoneFeed, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            status, headers, body = feed.respond(self.path, self.headers.get("If-None-Match"))
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            log.debug("zone feed: " + format, *args)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="zone-feed", daemon=True).start()
    log.info("zone feed on http://%s:%d%s", host, server.server_address[1], ZONES_PATH)
    return server
