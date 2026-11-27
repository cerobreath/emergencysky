from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import subprocess
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import h3
from PIL import Image, ImageDraw, ImageEnhance

from .bot import Animation
from .config import CITY_LATLON
from .maprender import BG, KYIV, LABEL, MUTED, OBLAST_LABELS, RED, WHITE, _badge, _font, track_color, track_shape
from .maprender_data import oblast_rings
from .taxonomy import default_taxonomy
from .tiles import ATTRIBUTION, basemap, lonlat_to_px
from .warning import ellipse_polygon

WIDTH, HEIGHT = 640, 480
FPS, FRAME_COUNT = 8, 32
HISTORY_SECONDS = 15 * 60
MAX_BYTES = 2_000_000
RENDER_TIMEOUT = 5.0
RECIPIENT_COLOR = (32, 224, 242)
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AlertView:
    longitude: float
    latitude: float
    zoom: float

    def project(self, latitude: float, longitude: float) -> tuple[float, float]:
        cx, cy = lonlat_to_px(self.longitude, self.latitude, self.zoom)
        x, y = lonlat_to_px(longitude, latitude, self.zoom)
        return WIDTH / 2 + x - cx, HEIGHT / 2 + y - cy


def recent_points(track, now):
    points = sorted((point for point in track.points if now - HISTORY_SECONDS <= point.ts <= now), key=lambda p: p.ts)
    return points or [track.last]


def alert_view(track, recipient, ellipse, now) -> AlertView:
    coordinates = [*ellipse_polygon(ellipse, 96), recipient, *(point.latlon for point in recent_points(track, now))]
    pixels = [lonlat_to_px(lon, lat, 0) for lat, lon in coordinates]
    left, right = min(x for x, _ in pixels), max(x for x, _ in pixels)
    top, bottom = min(y for _, y in pixels), max(y for _, y in pixels)
    zoom = min(10.5, math.log2(min((WIDTH - 96) / max(right - left, 1e-6),
                                 (HEIGHT - 160) / max(bottom - top, 1e-6))))
    longitude = (left + right) / 2 / 512 * 360 - 180
    latitude = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (top + bottom) / 2 / 512))))
    return AlertView(longitude, latitude, zoom)


def alert_background(view: AlertView, ellipse, recipient) -> Image.Image:
    image = basemap(view.longitude, view.latitude, view.zoom, WIDTH, HEIGHT, online=False)
    image = ImageEnhance.Brightness(image).enhance(1.15)
    draw = ImageDraw.Draw(image)
    for ring in oblast_rings():
        draw.line([view.project(lat, lon) for lon, lat in ring], fill=(83, 99, 128), width=1)
    overlay = Image.new("RGBA", image.size)
    ImageDraw.Draw(overlay).polygon([view.project(lat, lon) for lat, lon in ellipse_polygon(ellipse, 128)],
                                    fill=(*RED, 38), outline=(*RED, 255), width=2)
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)
    recipient_x, recipient_y = view.project(*recipient)
    occupied = [(recipient_x - 16, recipient_y - 18, recipient_x + 52, recipient_y + 18)]
    for name, lat, lon in [("Чернігів", *CITY_LATLON), *OBLAST_LABELS]:
        x, y = view.project(lat, lon)
        if not 12 < x < WIDTH - 12 or not 75 < y < HEIGHT - 65:
            continue
        text_x = min(x + 5, WIDTH - 12 - draw.textlength(name, font=_font(7)))
        text_y = y - 8
        box = draw.textbbox((text_x, text_y), name, font=_font(7))
        if any(box[0] < right and box[2] > left and box[1] < bottom and box[3] > top
               for left, top, right, bottom in occupied):
            text_y = y + 16
            box = draw.textbbox((text_x, text_y), name, font=_font(7))
        if any(box[0] < right and box[2] > left and box[1] < bottom and box[3] > top
               for left, top, right, bottom in occupied):
            continue
        occupied.append(box)
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=LABEL)
        draw.text((text_x, text_y), name, font=_font(7), fill=LABEL, stroke_width=2, stroke_fill=BG)
    draw.rectangle((0, 0, WIDTH, 53), fill=BG)
    draw.text((18, 9), "ЗОНА ЗАГРОЗИ · 15 ХВ", font=_font(10, True), fill=WHITE)
    draw.text((WIDTH - 48, 65), "Пн ↑", font=_font(7), fill=LABEL)
    draw.rectangle((0, HEIGHT - 42, WIDTH, HEIGHT), fill=BG)
    draw.text((18, HEIGHT - 40), "Бірюзовий — твоє місце · червоний — зона загрози", font=_font(6), fill=LABEL)
    draw.text((18, HEIGHT - 21), ATTRIBUTION, font=_font(5), fill=MUTED)
    return image


def visible_path(points, timestamp):
    visible = [point.latlon for point in points if point.ts <= timestamp]
    if not visible:
        return [points[0].latlon]
    for previous, following in zip(points, points[1:]):
        if previous.ts <= timestamp < following.ts:
            fraction = (timestamp - previous.ts) / (following.ts - previous.ts)
            visible.append((previous.lat + fraction * (following.lat - previous.lat),
                            previous.lon + fraction * (following.lon - previous.lon)))
            break
    return visible


def alert_frame(background, view, track, recipient, now, fraction) -> Image.Image:
    image = background.copy()
    points = recent_points(track, now)
    timestamp = points[0].ts + (now - points[0].ts) * fraction
    path = [view.project(*position) for position in visible_path(points, timestamp)]
    draw = ImageDraw.Draw(image)
    color = track_color(track, default_taxonomy())
    if len(path) > 1:
        draw.line(path, fill=BG, width=7, joint="curve")
        draw.line(path, fill=color, width=3, joint="curve")
    for x, y in path[:-1]:
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=color)
    _badge(image, *path[-1], track_shape(track, default_taxonomy()), color, track.heading.value, 13)
    draw = ImageDraw.Draw(image)
    x, y = view.project(*recipient)
    draw.ellipse((x - 12, y - 12, x + 12, y + 12), fill=BG, outline=WHITE, width=2)
    draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill=RECIPIENT_COLOR)
    draw.rounded_rectangle((x + 14, y - 10, x + 44, y + 12), radius=4, fill=BG)
    draw.text((x + 17, y - 9), "Ти", font=_font(8, True), fill=WHITE, stroke_width=2, stroke_fill=BG)
    when = datetime.fromtimestamp(timestamp, KYIV)
    draw.text((18, 33), f"Історія руху · {when:%H:%M:%S} (Київ)", font=_font(6), fill=MUTED)
    return image


def render_animation(track, recipient, ellipse, now, timeout=RENDER_TIMEOUT) -> bytes:
    deadline = time.monotonic() + timeout - 0.15
    view = alert_view(track, recipient, ellipse, now)
    background = alert_background(view, ellipse, recipient)
    raw = io.BytesIO()
    for index in range(FRAME_COUNT):
        if time.monotonic() >= deadline:
            raise TimeoutError("animation frames exceeded the render deadline")
        frame = alert_frame(background, view, track, recipient, now, min(1, index / (FRAME_COUNT - FPS)))
        raw.write(frame.tobytes())
    with tempfile.TemporaryDirectory(prefix="threatmap-animation-") as directory:
        output = Path(directory) / "alert.mp4"
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("animation exceeded the render deadline")
        subprocess.run([
            "/usr/bin/ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pixel_format", "rgb24",
            "-video_size", f"{WIDTH}x{HEIGHT}", "-framerate", str(FPS), "-i", "pipe:0", "-an",
            "-c:v", "libx264", "-threads", "1", "-preset", "veryfast", "-crf", "27", "-pix_fmt", "yuv420p",
            "-maxrate", "1400k", "-bufsize", "1400k", "-movflags", "+faststart", str(output),
        ], input=raw.getvalue(), capture_output=True, check=True, timeout=remaining)
        if output.stat().st_size > MAX_BYTES:
            raise ValueError("animation exceeds 2 MB")
        return output.read_bytes()


class AnimationCache:
    def __init__(self, capacity=32, timeout=RENDER_TIMEOUT):
        self.capacity, self.timeout = capacity, timeout
        self.entries = OrderedDict()

    def key(self, track, cell, ellipse):
        revision = [track.id, track.updated_ts, track.msg_keys, track.type_candidates, track.count,
                    [(point.ts, point.lat, point.lon) for point in track.points], track.heading.value, ellipse]
        return json.dumps(revision, sort_keys=True, separators=(",", ":")), cell

    async def _render(self, track, recipient, ellipse, now):
        try:
            mp4 = await asyncio.wait_for(asyncio.to_thread(render_animation, track, recipient, ellipse, now, self.timeout),
                                         timeout=self.timeout)
            return Animation(mp4)
        except Exception as error:
            log.warning("alert animation unavailable (%s); using PNG", type(error).__name__)
            return None

    async def get(self, track, subscriber, ellipse, now):
        cell = h3.latlng_to_cell(subscriber.latitude, subscriber.longitude, 10)
        key = self.key(track, cell, ellipse)
        if key not in self.entries:
            self.entries[key] = asyncio.create_task(self._render(track, h3.cell_to_latlng(cell), ellipse, now))
            while len(self.entries) > self.capacity:
                self.entries.popitem(last=False)
        self.entries.move_to_end(key)
        return await asyncio.shield(self.entries[key])
