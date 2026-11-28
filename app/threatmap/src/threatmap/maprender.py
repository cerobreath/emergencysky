from __future__ import annotations

import io
import math
import os
from dataclasses import dataclass
from datetime import datetime
from functools import cache, lru_cache
from zoneinfo import ZoneInfo

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .alert import type_short
from .config import CITY_LATLON, NEAR_RING_KM
from .gazetteer import default_gazetteer
from .geo import ORIGINS, bearing_deg, dist_to_city_km, haversine_km
from .models import TargetStatus
from .motion import NEAR_GUARD_KM, Estimate, course, estimate, pale, pawn_spots, track_dist_km
from .taxonomy import Taxonomy, default_taxonomy
from .tiles import ATTRIBUTION, basemap, lonlat_to_px
from .tracker import Track, TrackPoint

KYIV = ZoneInfo("Europe/Kyiv")
SAME_SPOT_KM = 3


def stacks(tracks: list[Track], threat_ids: set[int], tax: Taxonomy) -> list[list[Track]]:
    groups: list[list[Track]] = []
    for t in sorted(tracks, key=lambda t: -t.updated_ts):
        key = (type_short(t, tax), t.id in threat_ids, t.status == TargetStatus.LOST)
        if t.route:
            groups.append([t])
            continue
        for g in groups:
            r = g[0]
            if r.route or (type_short(r, tax), r.id in threat_ids, r.status == TargetStatus.LOST) != key:
                continue
            if (t.last and r.last and haversine_km(t.last.latlon, r.last.latlon) < SAME_SPOT_KM
                    or not t.last and not r.last and (t.area or "") == (r.area or "")):
                g.append(t)
                break
        else:
            groups.append([t])
    return groups


def headcount(tracks: list[Track]) -> int:
    return sum(t.count or 1 for t in tracks)


def _tail_spots(t: Track, now: int) -> list[TrackPoint]:
    recent = [p for p in t.points if now - p.ts <= TAIL_S] or t.points[-1:]
    spots: list[TrackPoint] = []
    for p in recent:
        if spots and haversine_km(spots[-1].latlon, p.latlon) < SAME_SPOT_KM:
            spots[-1] = p
        else:
            spots.append(p)
    return spots[-6:]


@dataclass
class _Pill:
    priority: int
    positions: list[tuple[float, float]]
    text: str
    color: tuple[int, ...]


W, H = 1080, 1350
TOP = 150
SS = 2
BG = (7, 11, 19)
RED, AMBER, VIOLET = (255, 77, 109), (255, 176, 32), (180, 150, 255)
WHITE, MUTED, LABEL = (245, 247, 250), (150, 160, 180), (205, 212, 225)
TAIL_S = 15 * 60
CITY_ZOOM_KM = 45.0

OBLAST_LABELS = [
    ("Ніжин", 51.04647, 31.88063), ("Прилуки", 50.59509, 32.38667), ("Новгород-Сіверський", 52.00426, 33.27799),
    ("Корюківка", 51.77445, 32.25129), ("Сновськ", 51.81875, 31.94490), ("Городня", 51.89154, 31.59555),
    ("Ріпки", 51.80364, 31.09315), ("Мена", 51.52279, 32.21638), ("Бахмач", 51.18268, 32.82910),
    ("Козелець", 50.91606, 31.11675), ("Ічня", 50.86234, 32.39101), ("Семенівка", 52.17853, 32.57755),
    ("Славутич", 51.5201, 30.7562), ("Березна", 51.57789, 31.79028),
]
_USER_FONTS = os.path.expanduser("~/Library/Fonts")
_FONTS = {
    False: [os.environ.get("THREATMAP_FONT", ""), "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            f"{_USER_FONTS}/DejaVuSans.ttf", "/Library/Fonts/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf"],
    True: [os.environ.get("THREATMAP_FONT_BOLD", ""), "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
           f"{_USER_FONTS}/DejaVuSans-Bold.ttf", "/Library/Fonts/DejaVuSans-Bold.ttf",
           "/System/Library/Fonts/Supplemental/Arial Bold.ttf"],
}


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False):
    for p in _FONTS[bold]:
        if p and os.path.exists(p):
            return ImageFont.truetype(p, size * SS)
    return ImageFont.load_default()


@dataclass
class Viewport:
    lon: float
    lat: float
    zoom: float
    name: str


def _fit(lon0: float, lon1: float, lat0: float, lat1: float, name: str, max_zoom: float = 11.0) -> Viewport:
    aw, ah = W * 0.86, (H - TOP) * 0.86
    x0, y0 = lonlat_to_px(lon0, lat1, 0)
    x1, y1 = lonlat_to_px(lon1, lat0, 0)
    z = math.log2(min(aw / max(x1 - x0, 1e-9), ah / max(y1 - y0, 1e-9)))
    return Viewport((lon0 + lon1) / 2, (lat0 + lat1) / 2, min(z, max_zoom), name)


OBLAST_VIEW = _fit(30.45, 33.65, 50.3, 52.38, "oblast")


def city_view(tracks: list[Track], threat_ids: set[int], now: int, ests: dict | None = None) -> Viewport:
    lats = [CITY_LATLON[0] - 0.14, CITY_LATLON[0] + 0.14]
    lons = [CITY_LATLON[1] - 0.22, CITY_LATLON[1] + 0.22]
    for t in tracks:
        if t.id in threat_ids:
            now_at = [ests[t.id]] if ests and t.id in ests else []
            for p in [p for p in t.points if now - p.ts <= TAIL_S] + now_at:
                if dist_to_city_km(p.latlon) <= 70:
                    lats.append(p.lat)
                    lons.append(p.lon)
            for lat, lon, _ in t.route:
                if dist_to_city_km((lat, lon)) <= 45:
                    lats.append(lat)
                    lons.append(lon)
    return _fit(min(lons), max(lons), min(lats), max(lats), "city", max_zoom=11.5)


def recipient_view(tracks: list[Track], now: int, ests: dict, recipient: tuple[float, float] | None,
                   zone: list[tuple[float, float]]) -> Viewport:
    center = recipient or (zone[0] if zone else CITY_LATLON)
    spots = [(center[0] - 0.14, center[1] - 0.22), (center[0] + 0.14, center[1] + 0.22)]
    for t in tracks:
        spots += [p.latlon for p in t.points if now - p.ts <= TAIL_S]
        if t.id in ests:
            spots.append((ests[t.id].lat, ests[t.id].lon))
    lats, lons = [lat for lat, _ in spots], [lon for _, lon in spots]
    vp = _fit(min(lons), max(lons), min(lats), max(lats), "city", max_zoom=11.5)
    return vp if vp.zoom >= OBLAST_VIEW.zoom + 0.8 else Viewport(vp.lon, vp.lat, vp.zoom, "oblast")


class Proj:
    def __init__(self, v: Viewport):
        self.v = v
        self.cx, self.cy = lonlat_to_px(v.lon, v.lat, v.zoom)
        self.ox, self.oy = W * SS / 2, (TOP + (H - TOP) / 2) * SS

    def __call__(self, lat: float, lon: float) -> tuple[float, float]:
        x, y = lonlat_to_px(lon, lat, self.v.zoom)
        return (self.ox + (x - self.cx) * SS, self.oy + (y - self.cy) * SS)

    def km(self, km: float) -> float:
        px_per_km = 512 * 2 ** self.v.zoom / (40075.0 * math.cos(math.radians(self.v.lat)))
        return km * px_per_km * SS


_SHAPE_BY_ID = {"geran5": "banderol", "banderol": "banderol", "balloon": "unknown"}
_SHAPE_BY_CLASS = {"strike_uav_piston": "shahed", "decoy": "shahed", "loitering_munition": "shahed",
                   "strike_uav_jet": "jet", "recon_uav": "recon", "light_cruise_missile": "banderol",
                   "cruise_missile": "cruise", "ballistic": "ballistic", "guided_bomb": "kab"}
TYPE_COLORS = {
    "shahed": (247, 222, 74),
    "jet": (255, 138, 36),
    "cruise": (255, 70, 70),
    "banderol": (132, 226, 64),
    "kab": (214, 128, 64),
    "ballistic": (234, 96, 255),
    "recon": (96, 200, 255),
    "unknown": (205, 212, 224),
}


def _shape(type_id: str | None, cls: str | None) -> str:
    return _SHAPE_BY_ID.get(type_id or "") or _SHAPE_BY_CLASS.get(cls or "", "unknown")


def _arc(cx, cy, rx, ry, a0, a1, n=8):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def _mirror(half):
    return half + [(100 - x, y) for x, y in reversed(half) if x != 50]


_GLYPHS = {
    "shahed": _mirror(_arc(50, 17, 6, 11, -90, 0) + [
        (56, 30), (92, 73), (94.5, 71.5), (96.5, 74), (96.5, 84.5), (94, 85.5),
        (89, 82.5), (58, 79), (57.5, 86), (55, 89.5), (66, 90.5), (66.5, 93.5), (50, 94)]),
    "jet": _mirror(_arc(50, 24, 4.5, 20, -90, 0) + [
        (55, 38), (86, 78), (88.5, 77), (89.5, 86), (86.5, 87.5), (62.5, 83.5),
        (60, 83.5), (60, 93), (57.5, 96.5), (50, 96.5)]),
    "cruise": _mirror(_arc(50, 15, 4.2, 12, -90, 0) + [
        (54.2, 38), (86, 56), (86.5, 60.5), (54.2, 50), (54.2, 84), (63, 92.5), (63, 96.5),
        (54.7, 93.5), (53.5, 97.5), (50, 97.5)]),
    "banderol": _mirror(_arc(50, 17, 3.8, 13, -90, 0) + [
        (53.8, 50), (70, 64), (70, 68.5), (53.8, 62), (53.8, 86), (60.5, 93.5), (60.5, 97),
        (54.3, 94.5), (53, 98), (50, 98)]),
    "ballistic": _mirror([(50, 2), (52.5, 12), (54.5, 24), (56, 36), (56, 79), (64.5, 90.5),
                          (64.5, 96), (56, 93.5), (54.5, 97), (50, 97)]),
    "kab": _mirror(_arc(50, 24, 9.5, 17, -90, 0) + [
        (59.5, 34), (95, 38), (95.5, 42), (59.5, 42.5), (59, 62), (57, 74), (54.5, 81),
        (66, 90), (64, 94), (54, 88.5), (53, 92), (50, 92)]),
    "recon": _mirror(_arc(50, 22, 5.5, 14, -90, 0) + [
        (55.5, 32), (95, 34), (96, 41), (55.5, 43), (54, 52), (52, 80), (66, 87), (66, 91.5),
        (52, 90), (51, 94), (50, 94)]),
}
_ACCENTS = {
    "jet": [(55, 96.5), (54, 103), (50, 115), (46, 103), (45, 96.5)],
    "kab": _arc(50, 15.5, 6.5, 8, 0, 360, 24),
}
_K = 3


def _glyph_pts(shape: str, cx: float, cy: float, size: float, heading: float | None):
    a = math.radians(heading or 0)
    ca, sa, g = math.cos(a), math.sin(a), size / 100
    return [(cx + ((x - 50) * ca - (y - 50) * sa) * g, cy + ((x - 50) * sa + (y - 50) * ca) * g)
            for x, y in _GLYPHS[shape]]


def _grow(mask: Image.Image, px: int) -> Image.Image:
    left = 2 * px + 1
    while left > 1:
        step = min(left, 15) | 1
        mask = mask.filter(ImageFilter.MaxFilter(step))
        left -= step - 1
    return mask


SPRITE_HEADING_STEP = 5


def _badge(img: Image.Image, x: float, y: float, shape: str, color, heading: float | None, r: float) -> None:
    q = None if heading is None else (round(heading / SPRITE_HEADING_STEP) * SPRITE_HEADING_STEP) % 360
    spr, half, bx, by = _sprite(shape, tuple(color), q, round(r, 1))
    img.paste(spr, (int(x - half) + bx, int(y - half) + by), spr)


@lru_cache(maxsize=256)
def _sprite(shape: str, color: tuple, heading: float | None, r: float) -> tuple[Image.Image, int, int, int]:
    q = max(0.4, min(2.0, r / (32 * SS)))
    half = int(r * 2.2 + 12 * SS * q) + 4
    n = half * 2 * _K
    c = n / 2
    R = r * _K
    body = Image.new("L", (n, n), 0)
    bd = ImageDraw.Draw(body)
    ring = None
    accent = None
    if shape in _GLYPHS:
        bd.polygon(_glyph_pts(shape, c, c, 2 * R, heading), fill=255)
        if shape in _ACCENTS:
            accent = Image.new("L", (n, n), 0)
            g, ca, sa = 2 * R / 100, math.cos(math.radians(heading or 0)), math.sin(math.radians(heading or 0))
            a_pts = [(c + ((x - 50) * ca - (y - 50) * sa) * g, c + ((x - 50) * sa + (y - 50) * ca) * g)
                     for x, y in _ACCENTS[shape]]
            ImageDraw.Draw(accent).polygon(a_pts, fill=255)
        if heading is None:
            ring = R * 1.25
    else:
        Rd = R * 0.62
        bd.ellipse([c - Rd, c - Rd, c + Rd, c + Rd], fill=255)
        if heading is not None:
            tip = 1.62
            a = math.radians(heading)
            th = math.acos(1 / tip)
            bd.polygon([(c + Rd * math.sin(a + th), c - Rd * math.cos(a + th)),
                        (c + Rd * tip * math.sin(a), c - Rd * tip * math.cos(a)),
                        (c + Rd * math.sin(a - th), c - Rd * math.cos(a - th))], fill=255)
    outline = _grow(body, max(1, int(max(1.3 * SS, 2.6 * SS * q) * _K)))
    glow = _grow(body, max(1, int(2 * SS * q * _K))).filter(ImageFilter.GaussianBlur(R * 0.35)) \
        .point(lambda v: int(v * 0.75))

    spr = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    spr.paste(color + (255,), (0, 0, n, n), glow)
    if ring:
        rm = Image.new("L", (n, n), 0)
        rd, dr = ImageDraw.Draw(rm), max(1.1 * SS, 2.0 * SS * q) * _K
        k = max(10, int(2 * math.pi * ring / (max(5.5 * SS, 9 * SS * q) * _K)))
        for i in range(k):
            px, py = c + ring * math.cos(2 * math.pi * i / k), c + ring * math.sin(2 * math.pi * i / k)
            rd.ellipse([px - dr, py - dr, px + dr, py + dr], fill=255)
        spr.paste(BG + (255,), (0, 0, n, n), _grow(rm, max(1, int(1.4 * SS * q * _K))))
        spr.paste(color + (255,), (0, 0, n, n), rm)
    if accent is not None:
        spr.paste(BG + (255,), (0, 0, n, n), _grow(accent, max(1, int(1.6 * SS * q * _K))))
    spr.paste(BG + (255,), (0, 0, n, n), outline)
    spr.paste(color + (255,), (0, 0, n, n), body)
    if accent is not None:
        tint = tuple(int(v + (255 - v) * 0.55) for v in color)
        spr.paste(tint + (255,), (0, 0, n, n), accent)
    if shape not in _GLYPHS:
        base_font = _font(10, True)
        f = ImageFont.truetype(base_font.path, int(R * 0.8)) if hasattr(base_font, "path") else base_font
        ImageDraw.Draw(spr).text((c, c + R * 0.03), "?", fill=BG + (255,), font=f, anchor="mm")
    spr = spr.resize((n // _K, n // _K), Image.Resampling.LANCZOS)
    box = spr.getchannel("A").getbbox() or (0, 0, 1, 1)
    return spr.crop(box), half, box[0], box[1]


def _catmull_rom(pts: list[tuple[float, float]], per_seg: int = 24) -> list[tuple[float, float]]:
    clean = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 2:
            clean.append(p)
    if len(clean) == 2:
        (x0, y0), (x1, y1) = clean
        return [(x0 + (x1 - x0) * k / per_seg, y0 + (y1 - y0) * k / per_seg) for k in range(per_seg + 1)]
    if len(clean) < 2:
        return clean
    P = [(2 * clean[0][0] - clean[1][0], 2 * clean[0][1] - clean[1][1])] + clean + \
        [(2 * clean[-1][0] - clean[-2][0], 2 * clean[-1][1] - clean[-2][1])]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]

        def tj(ti, a, b):
            return ti + max(math.hypot(b[0] - a[0], b[1] - a[1]), 1e-6) ** 0.5

        t0 = 0.0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        for k in range(per_seg):
            t = t1 + (t2 - t1) * k / per_seg

            def lerp(a, b, ta, tb, t=t):
                w = (t - ta) / (tb - ta)
                return (a[0] + (b[0] - a[0]) * w, a[1] + (b[1] - a[1]) * w)

            a1, a2, a3 = lerp(p0, p1, t0, t1), lerp(p1, p2, t1, t2), lerp(p2, p3, t2, t3)
            b1, b2 = lerp(a1, a2, t0, t2), lerp(a2, a3, t1, t3)
            out.append(lerp(b1, b2, t1, t2))
    out.append(clean[-1])
    return out


def _paste_mask(img: Image.Image, mask: Image.Image, origin: tuple[int, int], color, blur: float = 0,
                gain: float = 1.0) -> None:
    m = mask.filter(ImageFilter.GaussianBlur(blur)) if blur else mask
    if gain != 1.0:
        m = m.point(lambda v: min(255, int(v * gain)))
    img.paste(color, (origin[0], origin[1], origin[0] + m.width, origin[1] + m.height), m)


def _layer(pts: list[tuple[float, float]], pad: float):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0 = int(min(xs) - pad), int(min(ys) - pad)
    m = Image.new("L", (int(max(xs) + pad) - x0 + 1, int(max(ys) + pad) - y0 + 1), 0)
    return m, (x0, y0)


def _tail(img: Image.Image, pts: list[tuple[float, float]], color, w_head: float) -> None:
    curve = _catmull_rom(pts)
    if len(curve) < 2:
        return
    seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(curve, curve[1:], strict=False)]
    total = sum(seg) or 1
    mask, (ox, oy) = _layer(curve, w_head * 4)
    md = ImageDraw.Draw(mask)
    s = 0.0
    for (a, b), L in zip(zip(curve, curve[1:], strict=False), seg, strict=True):
        s += L
        t = s / total
        alpha = int(255 * (0.06 + 0.94 * t ** 1.4))
        w = w_head * (0.35 + 0.65 * t)
        a_, b_ = (a[0] - ox, a[1] - oy), (b[0] - ox, b[1] - oy)
        md.line([a_, b_], fill=alpha, width=max(1, int(w)))
        md.ellipse([b_[0] - w / 2, b_[1] - w / 2, b_[0] + w / 2, b_[1] + w / 2], fill=alpha)
    _paste_mask(img, mask, (ox, oy), color, blur=w_head * 1.2, gain=0.55)
    _paste_mask(img, mask, (ox, oy), color)


def _along(curve: list[tuple[float, float]], frac: float) -> tuple[float, float, float]:
    seg = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(curve, curve[1:], strict=False)]
    goal, s = frac * sum(seg), 0.0
    for (a, b), L in zip(zip(curve, curve[1:], strict=False), seg, strict=True):
        if s + L >= goal and L > 0:
            k = (goal - s) / L
            return a[0] + k * (b[0] - a[0]), a[1] + k * (b[1] - a[1]), math.degrees(math.atan2(b[0] - a[0], a[1] - b[1]))
        s += L
    a, b = curve[-2], curve[-1]
    return b[0], b[1], math.degrees(math.atan2(b[0] - a[0], a[1] - b[1]))


PAWN_GAP = 1.3


def _spread(spots: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    near = min((math.hypot(a[0] - b[0], a[1] - b[1]) for i, a in enumerate(spots) for b in spots[i + 1:]),
               default=0)
    if not 0 < near < gap:
        return spots
    k, (hx, hy) = gap / near, spots[0]
    return [(hx + (x - hx) * k, hy + (y - hy) * k) for x, y in spots]


STREAM_PAWNS_MAX = 12


def _dashed(img: Image.Image, a, b, color, w: float, dash: float, gap: float, stop_short: float = 0) -> None:
    L = math.hypot(b[0] - a[0], b[1] - a[1]) - stop_short
    if L <= 0:
        return
    ux, uy = (b[0] - a[0]) / (L + stop_short), (b[1] - a[1]) / (L + stop_short)
    mask, (ox, oy) = _layer([a, b], w * 2)
    md = ImageDraw.Draw(mask)
    s = 0.0
    while s < L:
        e = min(L, s + dash)
        md.line([(a[0] + ux * s - ox, a[1] + uy * s - oy), (a[0] + ux * e - ox, a[1] + uy * e - oy)], fill=255,
                width=max(1, int(w)))
        s = e + gap
    _paste_mask(img, mask, (ox, oy), color)


def _dotted_circle(img: Image.Image, c, r: float, color, dot_r: float, step: float, fill_alpha: int = 0,
                   alpha: int = 200) -> None:
    n = max(12, int(2 * math.pi * r / step))
    mask, (ox, oy) = _layer([(c[0] - r, c[1] - r), (c[0] + r, c[1] + r)], dot_r * 3)
    md = ImageDraw.Draw(mask)
    if fill_alpha:
        md.ellipse([c[0] - ox - r, c[1] - oy - r, c[0] - ox + r, c[1] - oy + r], fill=fill_alpha)
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = c[0] - ox + r * math.cos(a), c[1] - oy + r * math.sin(a)
        md.ellipse([x - dot_r, y - dot_r, x + dot_r, y + dot_r], fill=alpha)
    _paste_mask(img, mask, (ox, oy), color)


def _dotted_polygon(img: Image.Image, pts: list[tuple[float, float]], color, dot_r: float, step: float,
                    fill_alpha: int = 0, alpha: int = 200) -> None:
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    if fill_alpha:
        md.polygon(pts, fill=fill_alpha)
    for a, b in zip(pts, pts[1:] + pts[:1], strict=True):
        n = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
        for i in range(n):
            x, y = a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n
            if -dot_r <= x <= img.width + dot_r and -dot_r <= y <= img.height + dot_r:
                md.ellipse([x - dot_r, y - dot_r, x + dot_r, y + dot_r], fill=alpha)
    _paste_mask(img, mask, (0, 0), color)


RECIPIENT_C = (32, 224, 242)


def _recipient_mark(img: Image.Image, placer: Placer, x: float, y: float) -> None:
    _dot(img, x, y, 13 * SS, RECIPIENT_C)
    d = ImageDraw.Draw(img)
    d.ellipse([x - 13 * SS, y - 13 * SS, x + 13 * SS, y + 13 * SS], outline=WHITE, width=4 * SS)
    placer.reserve((x - 18 * SS, y - 18 * SS, x + 18 * SS, y + 18 * SS))
    _place_pill(d, placer, x, y, "Ти", tuple(int(c * 0.22) for c in RECIPIENT_C), RECIPIENT_C)


def _text(d, xy, text, size, fill, bold=False, anchor="lm"):
    d.text(xy, text, fill=fill, font=_font(size, bold), anchor=anchor, stroke_width=4 * SS, stroke_fill=BG)


class Placer:
    def __init__(self):
        self.rects: list[tuple[float, float, float, float]] = []

    def free(self, r) -> bool:
        x0, y0, x1, y1 = r
        if x0 < 4 * SS or x1 > W * SS - 4 * SS or y0 < TOP * SS or y1 > H * SS - 30 * SS:
            return False
        return all(x1 < a or x0 > c or y1 < b or y0 > d for a, b, c, d in self.rects)

    def reserve(self, r) -> None:
        self.rects.append(r)

    def reserve_line(self, pts: list[tuple[float, float]], w: float, step: float = 10 * SS) -> None:
        for a, b in zip(pts, pts[1:], strict=False):
            k = max(1, int(math.hypot(b[0] - a[0], b[1] - a[1]) / step))
            for i in range(k + 1):
                x, y = a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k
                self.rects.append((x - w, y - w, x + w, y + w))


def _pill_rect(d, x, y, text, anchor, size):
    left, t, r, b = d.textbbox((0, 0), text, font=_font(size, True))
    w, h = r - left + 30 * SS, b - t + 20 * SS
    x0 = x if anchor == "l" else x - w / 2 if anchor == "m" else x - w
    return (x0, y - h / 2, x0 + w, y + h / 2)


def _place_pill(d, placer: Placer, hx, hy, text, bg, fg, size=30) -> bool:
    off = 30 * SS
    for dx, dy, anc in ((off, -off, "l"), (-off, -off, "r"), (off, off, "l"), (-off, off, "r"),
                        (off, 0, "l"), (-off, 0, "r"), (0, -1.6 * off, "m"), (0, 1.6 * off, "m")):
        r = _pill_rect(d, hx + dx, hy + dy, text, anc, size)
        if placer.free(r):
            placer.reserve(r)
            d.rounded_rectangle(r, radius=(r[3] - r[1]) / 2, fill=bg, outline=fg, width=SS)
            d.text((r[0] + 15 * SS, (r[1] + r[3]) / 2), text, fill=fg, font=_font(size, True), anchor="lm")
            return True
    return False


def _place_text(d, placer: Placer, x, y, text, size, fill, bold=False) -> bool:
    f = _font(size, bold)
    left, t, r, b = d.textbbox((0, 0), text, font=f, anchor="lm")
    for dx, anc in ((12 * SS, "l"), (-12 * SS, "r")):
        w = r - left
        x0 = x + dx if anc == "l" else x + dx - w
        rect = (x0 - 4 * SS, y + t - 4 * SS, x0 + w + 4 * SS, y + b + 4 * SS)
        if placer.free(rect):
            placer.reserve(rect)
            d.ellipse([x - 5 * SS, y - 5 * SS, x + 5 * SS, y + 5 * SS], fill=fill)
            d.text((x0, y), text, fill=fill, font=f, anchor="lm", stroke_width=4 * SS, stroke_fill=BG)
            return True
    return False


def _place_name(name: str | None) -> str:
    if not name:
        return "?"
    for p in default_gazetteer().by_name.get(name.lower(), []):
        return p.name
    return name


def _city_labels(pr: Proj) -> list[tuple[str, float, float]]:
    out = []
    for places in default_gazetteer().by_name.values():
        for p in places:
            if p.lat is not None and p.lon is not None and p.mentions >= 60 and p.kind.startswith("НП") and 4 < dist_to_city_km((p.lat, p.lon)) < 60:
                x, y = pr(p.lat, p.lon)
                if 0 < x < W * SS and TOP * SS < y < H * SS:
                    out.append((p.name, p.lat, p.lon))
    seen, uniq = set(), []
    for n, la, lo in out:
        if n not in seen:
            seen.add(n)
            uniq.append((n, la, lo))
    return uniq[:18]


def track_shape(t: Track, tax: Taxonomy) -> str:
    if not t.type_candidates:
        return "unknown"
    tid = t.type_candidates[0]
    return _shape(tid, tax.cls(tid))


def track_color(t: Track, tax: Taxonomy):
    return TYPE_COLORS[track_shape(t, tax)]


def _dim(col, k: float):
    return tuple(int(b + (c - b) * k) for c, b in zip(col, BG, strict=True))


def _threat_ring(img: Image.Image, pts: list[tuple[float, float]], r: float) -> None:
    w = int(max(2.2 * SS, min(4 * SS, r * 0.12)))
    m, (ox, oy) = _layer(pts, r + r * 0.9 + 8 * SS)
    outer, inner = m.copy(), m
    do, di = ImageDraw.Draw(outer), ImageDraw.Draw(inner)
    for x, y in pts:
        x, y = x - ox, y - oy
        do.ellipse([x - r, y - r, x + r, y + r], fill=255)
        di.ellipse([x - r + w, y - r + w, x + r - w, y + r - w], fill=255)
    ring = ImageChops.subtract(outer, inner)
    _paste_mask(img, ring, (ox, oy), RED, blur=max(3 * SS, r * 0.25), gain=1.6)
    _paste_mask(img, ring, (ox, oy), RED)


def render(tracks: list[Track], now: int, threat_ids: set[int] | None = None, view: str = "auto",
           tax: Taxonomy | None = None, online_tiles: bool = True, degraded: str | None = None,
           city_alarm: bool = False, recipient: tuple[float, float] | None = None,
           zone: list[tuple[float, float]] | None = None) -> bytes:
    tax = tax or default_taxonomy()
    threat_ids = threat_ids or set()
    alive = [t for t in tracks if not t.closed]
    streams = [t for t in alive if t.route]
    live = [t for t in alive if t.last and not t.route]
    threatened = any(t.id in threat_ids for t in alive) or city_alarm
    if view == "auto":
        near = [t for t in alive if t.id in threat_ids and ((dist := track_dist_km(t)) is None or dist <= CITY_ZOOM_KM)]
        view = "city" if (near or city_alarm) else "oblast"
    gaz = default_gazetteer()
    ests: dict[int, Estimate] = {t.id: e for t in live if (e := estimate(t, now, tax, gaz))}
    if recipient or zone:
        vp = recipient_view(live, now, ests, recipient, zone or [])
    else:
        vp = city_view(live + streams, threat_ids, now, ests) if view == "city" else OBLAST_VIEW
    pr = Proj(vp)

    base = basemap(vp.lon, vp.lat, vp.zoom + math.log2(SS), W * SS, (H + TOP) * SS, online=online_tiles)
    base = ImageEnhance.Brightness(base).enhance(1.15)
    img = Image.new("RGB", (W * SS, H * SS), BG)
    img.paste(base, (0, 0))
    d = ImageDraw.Draw(img)

    from .maprender_data import oblast_rings

    for ring in oblast_rings():
        d.line([pr(lat, lon) for lon, lat in ring], fill=(120, 140, 185), width=3 * SS)
    side_pills: list[_Pill] = []
    if vp.name == "oblast":
        for origin, what in _from_side(alive, tax).items():
            edge = origin_edge(origin)
            if not edge:
                continue
            seg, exit_pt, brg = edge
            _origin_glow(img, [pr(lat, lon) for lat, lon in seg], ORIGIN_GRAY)
            b = math.radians(brg)
            q = (exit_pt[0] + 9 * math.cos(b) / 111.32, exit_pt[1] + 9 * math.sin(b) / (111.32 * math.cos(math.radians(exit_pt[0]))))
            _text(d, pr(*q), "?", 40, ORIGIN_GRAY, True, "mm")
            side_pills.append(_Pill(2, [pr(*exit_pt)], f"{what} · з боку {ORIGIN_FROM[origin]}", ORIGIN_GRAY))
    cx, cy = pr(*CITY_LATLON)
    if not zone:
        _dotted_circle(img, (cx, cy), pr.km(NEAR_RING_KM), (255, 110, 130), 2.6 * SS, 15 * SS, fill_alpha=14,
                       alpha=170)
    else:
        _dotted_polygon(img, [pr(lat, lon) for lat, lon in zone], RED, 3.2 * SS, 14 * SS, fill_alpha=46, alpha=230)
    placer = Placer()
    pills: list[_Pill] = []
    icons: list[tuple[float, float, str, tuple[int, ...], float | None, float]] = []
    rings: list[tuple[list[tuple[float, float]], float]] = []
    icon_size = 32 if vp.name == "city" else 26

    def ring_r(radius: float) -> float:
        return radius * 1.5 + 5 * SS

    stream_r = icon_size * SS * 0.42
    for t in sorted(streams, key=lambda t: t.id in threat_ids):
        col = track_color(t, tax)
        if vp.name == "city" and t.id not in threat_ids:
            col = _dim(col, 0.6)
        curve = _catmull_rom([pr(lat, lon) for lat, lon, _ in t.route]) if len(t.route) >= 2 else []
        if len(curve) < 2:
            continue
        k = min(t.count or 3, STREAM_PAWNS_MAX)
        stream_spots = [_along(curve, (i + 0.5) / k) for i in range(k)]
        ringed = set()
        if t.id in threat_ids:
            km = [math.hypot(x - cx, y - cy) / pr.km(1) for x, y, _ in stream_spots]
            ringed = {i for i, v in enumerate(km) if v <= NEAR_GUARD_KM} or {min(range(k), key=km.__getitem__)}
        shape = track_shape(t, tax)
        icons += [(x, y, shape, col, rot, stream_r) for x, y, rot in stream_spots]
        if ringed:
            rings.append(([stream_spots[i][:2] for i in sorted(ringed)], stream_r))
        stream_count = f" ~{t.count}" if t.count else ""
        label = f"{type_short(t, tax)}{stream_count} · {_place_name(t.route[0][2])} → {_place_name(t.route[-1][2])}"
        pills.append(_Pill(0 if t.id in threat_ids else 1, [_along(curve, f)[:2] for f in (0.5, 0.35, 0.65, 0.2, 0.8)],
                           label, RED if t.id in threat_ids else col))

    badge_r = icon_size * SS * 0.5
    for g in sorted(stacks(live, threat_ids, tax), key=lambda g: (g[0].id in threat_ids, g[0].updated_ts)):
        head = None
        for t in g[1:] + g[:1]:
            col = track_color(t, tax)
            if t.status == TargetStatus.LOST or pale(t, now, tax, gaz):
                col = _dim(col, 0.55)
            elif vp.name == "city" and t.id not in threat_ids:
                col = _dim(col, 0.6)
            pts = [pr(p.lat, p.lon) for p in _tail_spots(t, now)]
            if len(pts) >= 2:
                _tail(img, pts, col, 4.5 * SS)
            est = ests.get(t.id)
            spots = _spread([pr(*s) for s in pawn_spots(t, now, tax, gaz, est)], badge_r * PAWN_GAP)
            if est:
                _dashed(img, pts[-1], spots[0], col, 4 * SS, 11 * SS, 8 * SS, stop_short=badge_r * 0.7)
            placer.reserve_line(pts + spots[:1], 3 * SS)
            rot = est.deg if est else course(t, gaz)[0]
            shape = track_shape(t, tax)
            icons += [(x, y, shape, col, rot, badge_r) for x, y in reversed(spots)]
            if t.id in threat_ids:
                rings.append((spots, badge_r))
            head = spots[0]
        t, n = g[0], headcount(g)
        times = f"×{n} " if n > 1 else ""
        last = t.last
        assert last is not None and head is not None
        seen = datetime.fromtimestamp(last.ts, KYIV).strftime("%H:%M")
        label = f"{type_short(t, tax)} {times}· {_place_name(last.place)} · {seen}"
        pills.append(_Pill(0 if t.id in threat_ids else 1, [head], label, RED if t.id in threat_ids else col))

    for pts, r in rings:
        _threat_ring(img, pts, ring_r(r))
    for x, y, shape, col, rot, r in icons:
        _badge(img, x, y, shape, col, rot, r)
        icon_padding = r * 1.3 + 3 * SS
        placer.reserve((x - icon_padding, y - icon_padding, x + icon_padding, y + icon_padding))

    d.ellipse([cx - 14 * SS, cy - 14 * SS, cx + 14 * SS, cy + 14 * SS], fill=WHITE, outline=RED, width=6 * SS)
    city_size = 40 if vp.name == "city" else 34
    gap = 26 * SS
    city_spots = [((cx, cy + gap), "mt"), ((cx, cy - gap), "mb"), ((cx + gap, cy), "lm"), ((cx - gap, cy), "rm")]
    for xy, anc in city_spots:
        left, t_, r_, b_ = d.textbbox(xy, "Чернігів", font=_font(city_size, True), anchor=anc)
        rect = (left - 6 * SS, t_ - 4 * SS, r_ + 6 * SS, b_ + 6 * SS)
        if placer.free(rect):
            break
    else:
        xy, anc = city_spots[0]
        left, t_, r_, b_ = d.textbbox(xy, "Чернігів", font=_font(city_size, True), anchor=anc)
        rect = (left - 6 * SS, t_ - 4 * SS, r_ + 6 * SS, b_ + 6 * SS)
    placer.reserve(rect)
    placer.reserve((cx - 16 * SS, cy - 16 * SS, cx + 16 * SS, cy + 16 * SS))
    _text(d, xy, "Чернігів", city_size, WHITE, True, anc)
    if recipient:
        _recipient_mark(img, placer, *pr(*recipient))
        d = ImageDraw.Draw(img)

    for pill in sorted(pills + side_pills, key=lambda p: p.priority):
        if vp.name == "city" and pill.priority > 0:
            continue
        for ax, ay in pill.positions:
            if _place_pill(d, placer, ax, ay, pill.text, tuple(int(c * 0.22) for c in pill.color), pill.color):
                break

    labels = OBLAST_LABELS if vp.name == "oblast" else _city_labels(pr)
    for name, la, lo in labels:
        x, y = pr(la, lo)
        _place_text(d, placer, x, y, name, 26 if vp.name == "oblast" else 28, LABEL)

    when = header_time(alive, now)
    if recipient:
        status, dot = "Загроза для твого місця", _THREAT_C
    elif threatened:
        status, dot = "Загроза Чернігову", _THREAT_C
    elif degraded:
        status, dot = f"⚠ {degraded}", _WARN_C
    else:
        status, dot = (f"Місту загрози немає · цілей {headcount(alive)}" if alive else "Цілей немає"), _OK_C
    _header(img, when, status, dot)
    d = ImageDraw.Draw(img)
    d.text((W * SS - 16 * SS, H * SS - 14 * SS), ATTRIBUTION, fill=(120, 130, 150), font=_font(16), anchor="rb")

    out = img.resize((W, H), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


_OK_C, _THREAT_C, _WARN_C = (52, 211, 120), (255, 77, 109), (255, 176, 32)


def _rrect_alpha(img: Image.Image, box, radius: float, color, alpha: int) -> None:
    x0, y0, x1, y1 = (int(v) for v in box)
    m = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, x1 - x0 - 1, y1 - y0 - 1], radius=radius, fill=alpha)
    img.paste(color, (x0, y0, x1, y1), m)


def _dot(img: Image.Image, x: float, y: float, r: float, color) -> None:
    m = Image.new("L", (int(r * 8), int(r * 8)), 0)
    c = r * 4
    ImageDraw.Draw(m).ellipse([c - r, c - r, c + r, c + r], fill=255)
    _paste_mask(img, m, (int(x - c), int(y - c)), color, blur=r * 0.9, gain=1.3)
    _paste_mask(img, m, (int(x - c), int(y - c)), color)


def header_time(alive: list[Track], now: int) -> str:
    newest = max((t.updated_ts for t in alive), default=None)
    if newest:
        return f"інфо від {datetime.fromtimestamp(newest, KYIV):%H:%M}"
    return datetime.fromtimestamp(now, KYIV).strftime("%H:%M")


def _header(img: Image.Image, when: str, status: str, dot) -> None:
    d = ImageDraw.Draw(img)
    f = _font(30, True)
    left, t, r, b = d.textbbox((0, 0), status, font=f, anchor="lm")
    x0, y0, h = 24 * SS, 24 * SS, 64 * SS
    _rrect_alpha(img, (x0, y0, x0 + (r - left) + 82 * SS, y0 + h), h / 2, BG, 225)
    _dot(img, x0 + 32 * SS, y0 + h / 2, 9 * SS, dot)
    d = ImageDraw.Draw(img)
    d.text((x0 + 54 * SS, y0 + h / 2), status, fill=WHITE, font=f, anchor="lm")
    tf = _font(30)
    left, t, r, b = d.textbbox((0, 0), when, font=tf, anchor="lm")
    w = (r - left) + 40 * SS
    _rrect_alpha(img, (W * SS - 24 * SS - w, y0, W * SS - 24 * SS, y0 + h), h / 2, BG, 225)
    d = ImageDraw.Draw(img)
    d.text((W * SS - 24 * SS - w / 2, y0 + h / 2), when, fill=LABEL, font=tf, anchor="mm")


ORIGIN_FROM = {"bryansk": "Брянщини", "kursk": "Курщини", "sumy": "Сумщини", "belarus": "Білорусі", "kyiv": "Київщини"}
ORIGIN_GRAY = (205, 211, 223)
ORIGIN_EDGE_KM = 45


@cache
def origin_edge(origin: str) -> tuple[list[tuple[float, float]], tuple[float, float], float] | None:
    from .maprender_data import oblast_rings

    if origin not in ORIGINS:
        return None
    ring = [(lat, lon) for lon, lat in max(oblast_rings(), key=len)]
    cen = (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
    brg = bearing_deg(cen, ORIGINS[origin])

    def inside(p):
        c = False
        for (y1, x1), (y2, x2) in zip(ring, ring[1:] + ring[:1], strict=True):
            if (y1 > p[0]) != (y2 > p[0]) and p[1] < (x2 - x1) * (p[0] - y1) / (y2 - y1) + x1:
                c = not c
        return c

    p, b = cen, math.radians(brg)
    for _ in range(400):
        if not inside(p):
            break
        p = (p[0] + math.cos(b) / 111.32, p[1] + math.sin(b) / (111.32 * math.cos(math.radians(p[0]))))
    n = len(ring)
    i0 = min(range(n), key=lambda i: haversine_km(ring[i], p))
    lo = hi = i0
    while hi - lo < n - 1 and haversine_km(ring[(hi + 1) % n], p) <= ORIGIN_EDGE_KM:
        hi += 1
    while hi - lo < n - 1 and haversine_km(ring[(lo - 1) % n], p) <= ORIGIN_EDGE_KM:
        lo -= 1
    return [ring[i % n] for i in range(lo, hi + 1)], p, brg


def _origin_glow(img: Image.Image, pts: list[tuple[float, float]], color) -> None:
    if len(pts) < 2:
        return
    mask, (ox, oy) = _layer(pts, 30 * SS)
    ImageDraw.Draw(mask).line([(x - ox, y - oy) for x, y in pts], fill=200, width=16 * SS, joint="curve")
    _paste_mask(img, mask, (ox, oy), color, blur=10 * SS, gain=0.9)
    _paste_mask(img, mask, (ox, oy), color, blur=2 * SS, gain=0.55)


def _from_side(tracks: list[Track], tax: Taxonomy) -> dict[str, str]:
    by: dict[str, dict[str, int]] = {}
    for t in tracks:
        if not t.last and not t.route and not t.closed and t.origin in ORIGINS:
            k = type_short(t, tax)
            by.setdefault(t.origin, {})[k] = by.get(t.origin, {}).get(k, 0) + (t.count or 1)
    return {o: ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in kinds.items()) for o, kinds in by.items()}


def _speed_text(t: Track) -> str:
    if t.speed.value is not None:
        return f"≈{int(t.speed.value)} км/год"
    if isinstance(t.speed_stated.value, (int, float)):
        return f"{int(t.speed_stated.value)} км/год"
    return "? км/год"


def caption(tracks: list[Track], now: int, threat_ids: set[int], tax: Taxonomy | None = None,
            degraded: str | None = None, city_alarm: dict | None = None) -> str:
    tax = tax or default_taxonomy()
    lines = [f"⚠️ {degraded} — карта може бути неповною"] if degraded else []
    if city_alarm:
        when = datetime.fromtimestamp(city_alarm["ts"], KYIV).strftime("%H:%M")
        lines.append(f"🔴 Загроза Чернігову без місця цілі ({city_alarm.get('source') or '?'}, {when})")
    live = [t for t in tracks if not t.closed]
    for g in sorted(stacks(live, threat_ids, tax), key=lambda g: (g[0].id not in threat_ids, -g[0].updated_ts)):
        t, n = g[0], headcount(g)
        mark = "🔴" if t.id in threat_ids else ("🟣" if t.status == TargetStatus.LOST else "🟠")
        sp = _speed_text(t)
        lost = f" · не фіксується {round((now - t.lost_since) / 60)} хв" if t.lost_since else ""
        est = estimate(t, now, tax, default_gazetteer())
        if t.route:
            where = "потік " + " → ".join(_place_name(r[2]) for r in t.route)
            sp = "? км/год"
        elif t.last and est:
            where = f"{_place_name(t.last.place)} {round(est.age_min)} хв тому, зараз ≈{round(est.km)} км далі"
        elif t.last:
            where = _place_name(t.last.place)
        elif t.origin in ORIGINS:
            where = f"з боку {ORIGIN_FROM[t.origin]}, місце ?"
        else:
            where = f"{t.area or 'місце ?'} (без точки)"
        sp = "" if ((not t.last or t.route) and sp == "? км/год") else f" · {sp}"
        many = (f" ~{n}" if t.route else f" ×{n}") if n > 1 else ""
        lines.append(f"{mark} {type_short(t, tax)}{many} · {where}{sp}{lost}")
    return "\n".join(lines[:12]) or "Активних цілей немає"
