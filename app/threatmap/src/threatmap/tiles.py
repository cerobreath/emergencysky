from __future__ import annotations

import io
import logging
import math
from pathlib import Path

import httpx
from PIL import Image

from .config import ROOT

log = logging.getLogger(__name__)
TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}"
TILE_PX = 512
FETCH_PX = 256
CACHE = ROOT / "var" / "tiles" / "esri_dark_gray_base"
ATTRIBUTION = "© Esri, HERE, Garmin, © OpenStreetMap contributors"
_UA = {"User-Agent": "threatmap/0.1 (personal map renderer)"}


def lonlat_to_px(lon: float, lat: float, z: float) -> tuple[float, float]:
    n = TILE_PX * 2 ** z
    x = (lon + 180) / 360 * n
    lat = max(min(lat, 85.0511), -85.0511)
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def _tile(z: int, x: int, y: int, client: httpx.Client | None) -> Image.Image | None:
    p = CACHE / str(z) / str(x) / f"{y}.jpg"
    if p.exists():
        try:
            return Image.open(p).convert("RGB")
        except OSError:
            p.unlink(missing_ok=True)
    if client is None:
        return None
    url = TILE_URL.format(z=z, x=x, y=y)
    try:
        r = client.get(url, headers=_UA, timeout=10)
        r.raise_for_status()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(r.content)
        return Image.open(io.BytesIO(r.content)).convert("RGB")
    except (httpx.HTTPError, OSError) as e:
        log.warning("tile %s/%s/%s failed: %s", z, x, y, e)
        return None


def basemap(center_lon: float, center_lat: float, zoom: float, w: int, h: int,
            fallback=(17, 26, 43), online: bool = True) -> Image.Image:
    z256 = zoom + 1
    zi = max(0, min(16, math.ceil(z256)))
    scale = 2 ** (z256 - zi)
    cx, cy = lonlat_to_px(center_lon, center_lat, zi - 1)
    sw, sh = w / scale, h / scale
    x0, y0 = cx - sw / 2, cy - sh / 2
    T = FETCH_PX
    tx0, ty0 = int(x0 // T), int(y0 // T)
    tx1, ty1 = int((x0 + sw) // T), int((y0 + sh) // T)
    canvas = Image.new("RGB", ((tx1 - tx0 + 1) * T, (ty1 - ty0 + 1) * T), fallback)
    client = httpx.Client() if online else None
    try:
        for tx in range(tx0, tx1 + 1):
            for ty in range(ty0, ty1 + 1):
                t = _tile(zi, tx, ty, client)
                if t is not None:
                    canvas.paste(t, ((tx - tx0) * T, (ty - ty0) * T))
    finally:
        if client:
            client.close()
    left, top = x0 - tx0 * T, y0 - ty0 * T
    crop = canvas.crop((int(left), int(top), int(left + sw), int(top + sh)))
    return crop.resize((w, h), Image.LANCZOS)
