from __future__ import annotations

import io
import math
import os
import textwrap
from datetime import datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from .config import CITY_LATLON
from .geo import bearing_deg, haversine_km
from .warning import camf

tables = camf.tables
KYIV = ZoneInfo("Europe/Kyiv")
SIMULATION_LABEL = "симуляція доставки Galileo EWSS"


FIELD_NAMES_UK = {
    "A1": "Тип повідомлення", "A2": "Країна", "A3": "Провайдер", "A4": "Загроза", "A5": "Серйозність",
    "A6": "Тиждень початку", "A7": "Початок (хв тижня)", "A8": "Тривалість", "A9": "Бібліотека інструкцій",
    "A10": "Версія бібліотеки", "A11": "Інструкції", "A12": "Широта центру", "A13": "Довгота центру",
    "A14": "Велика піввісь", "A15": "Мала піввісь", "A16": "Азимут еліпса", "A17": "Тип дод. налаштувань",
    "A18": "Дод. налаштування",
}
MESSAGE_TYPES_UK = {0: "Тест", 1: "Тривога", 2: "Оновлення", 3: "Відбій"}
SEVERITY_UK = {0: "Невідомо", 1: "Помірна", 2: "Сувора", 3: "Екстремальна"}
DURATION_UK = {0: "невідомо", 1: "до 6 год", 2: "6–12 год", 3: "12–24 год"}
SETTINGS_UK = {0: "B1 уточнений еліпс", 1: "B2 центр загрози", 2: "B3 другий еліпс", 3: "B4 деталі загрози"}
HAZARD_UK = {1: "повітряний удар", 2: "кібератака", 3: "ядерний удар", 4: "біологічна загроза",
             5: "хімічна загроза", 113: "тестове сповіщення"}
COUNTRY_UK = {231: "Україна"}
INSTRUCTION_A_UK = {3: "В укриття: негайно сховайтеся в будівлі, залишайтеся там і слідкуйте за новинами",
                    4: "Спустіться в підвал або внутрішні кімнати нижніх поверхів"}
INSTRUCTION_A_SHORT = {3: "В укриття", 4: "У підвал"}
WEEKDAYS_UK = ("пн", "вт", "ср", "чт", "пт", "сб", "нд")
DIRECTIONS_UK = ("на північ", "на північний схід", "на схід", "на південний схід",
                 "на південь", "на південний захід", "на захід", "на північний захід")


def field_slices(bits: str) -> list[tuple[str, str, int, str]]:
    if len(bits) != tables.MEANINGFUL_BITS:
        raise ValueError("a CAMF frame has 122 meaningful bits")
    out, start = [], 0
    for code, name, width in tables.FIELD_LAYOUT:
        out.append((code, name, start, bits[start:start + width]))
        start += width
    return out


def hazard_uk(alert: camf.CamfAlert) -> str:
    code = int(alert.hazard)
    return HAZARD_UK.get(code) or camf.Hazard(code).name.replace("_", " ").lower()


def instruction_uk(alert: camf.CamfAlert, short: bool = False) -> str:
    instructions = alert.instructions
    if not isinstance(instructions, camf.Instructions):
        return f"національна інструкція #{instructions.value}"
    if not instructions.primary:
        return "—"
    table = INSTRUCTION_A_SHORT if short else INSTRUCTION_A_UK
    return table.get(instructions.primary) or instructions.primary_text or "—"


def compass_bearing(alert: camf.CamfAlert) -> float:
    return (90.0 - alert.azimuth_deg) % 180.0


def local_time(moment: datetime | None) -> str:
    if moment is None:
        return "невідомо"
    local = moment.astimezone(KYIV)
    utc_offset = local.utcoffset()
    assert utc_offset is not None
    offset = int(utc_offset.total_seconds() // 3600)
    return f"{WEEKDAYS_UK[local.weekday()]} {local:%H:%M} (Київ, UTC{offset:+d})"


@lru_cache(maxsize=1)
def _places() -> tuple[tuple[str, float, float, bool], ...]:
    try:
        from .gazetteer import default_gazetteer
        places = [(p.name, p.lat, p.lon, p.rank <= 1) for p in default_gazetteer().by_pid.values()
                  if p.lat is not None and p.lon is not None and p.in_oblast and (p.rank <= 1 or p.mentions >= 150)]
    except (OSError, ValueError, KeyError):
        places = []
    return tuple(places) or (("Чернігів", *CITY_LATLON, True),)


def centre_description(latitude: float, longitude: float) -> str:
    centre = (latitude, longitude)
    name, lat, lon, _ = min(_places(), key=lambda p: haversine_km(centre, (p[1], p[2])))
    distance = haversine_km((lat, lon), centre)
    city_km = haversine_km(centre, CITY_LATLON)
    city = "" if name == "Чернігів" else f" ({city_km:.0f} км від Чернігова)"
    if distance < 2:
        return f"біля н. п. {name}{city}"
    direction = DIRECTIONS_UK[int((bearing_deg((lat, lon), centre) + 22.5) // 45) % 8]
    return f"≈{distance:.0f} км {direction} від н. п. {name}{city}"


def field_meaning(code: str, value: str, alert: camf.CamfAlert) -> str:
    number = int(value, 2)
    match code:
        case "A1":
            return MESSAGE_TYPES_UK[number]
        case "A2":
            return COUNTRY_UK.get(number) or tables.COUNTRY_NAMES.get(number, f"код {number}")
        case "A3":
            return f"#{number} (код ще не призначено, симуляція)"
        case "A4":
            return hazard_uk(alert).capitalize()
        case "A5":
            return SEVERITY_UK[number]
        case "A6":
            return "поточний" if number == 0 else "наступний"
        case "A7":
            return local_time(alert.onset_utc)
        case "A8":
            return DURATION_UK[number]
        case "A9":
            return "міжнародна" if number == 0 else "національна"
        case "A10":
            return f"№{number + 1}"
        case "A11":
            instructions = alert.instructions
            if isinstance(instructions, camf.Instructions):
                return f"A{instructions.primary} {instruction_uk(alert, short=True)} · B{instructions.secondary}"
            return f"національна #{instructions.value}"
        case "A12":
            return f"{alert.latitude_deg:.5f}°"
        case "A13":
            return f"{alert.longitude_deg:.5f}°"
        case "A14":
            return f"{alert.semi_major_km:.1f} км"
        case "A15":
            return f"{alert.semi_minor_km:.1f} км"
        case "A16":
            return f"{alert.azimuth_deg:+.2f}° (курс {compass_bearing(alert):.0f}°)"
        case "A17":
            return SETTINGS_UK[number]
        case "A18":
            return f"0x{number:04x}" + (" (уточнення осей)" if alert.specific_settings_type == 0 else "")
    raise ValueError(f"unknown CAMF field {code}")


def summary(alert: camf.CamfAlert) -> list[str]:
    return [
        f"Загроза: {hazard_uk(alert)} · {SEVERITY_UK[int(alert.severity)]} · "
        f"{MESSAGE_TYPES_UK[int(alert.message_type)]}",
        f"Зона ≈ {2 * alert.semi_major_km:.0f} × {2 * alert.semi_minor_km:.0f} км, "
        f"центр {centre_description(alert.latitude_deg, alert.longitude_deg)}",
        f"З {local_time(alert.onset_utc)} · тривалість {DURATION_UK[int(alert.duration)]}",
        f"Дія: {instruction_uk(alert)}",
    ]


def caption(alert: camf.CamfAlert) -> str:
    when = alert.onset_utc.astimezone(KYIV).strftime("%H:%M") if alert.onset_utc else "?"
    return (f"📡 Galileo EWSS — {SIMULATION_LABEL}\n"
            f"{hazard_uk(alert).capitalize()} · {SEVERITY_UK[int(alert.severity)]} · з {when} · "
            f"{instruction_uk(alert, short=True)}\n"
            f"Кадр CAMF 122 біти (Issue 1.2): так його отримав би телефон без інтернету й мобільного зв'язку.")


def text_reply(alert: camf.CamfAlert, bits: str) -> str:
    rows = [f"{code} {FIELD_NAMES_UK[code]}: {value} → {field_meaning(code, value, alert)}"
            for code, _, _, value in field_slices(bits)]
    return "\n".join([SIMULATION_LABEL, *summary(alert), "", "CAMF по полях:", *rows, "", "CAMF (122 біти):", bits])


S = 2
W = 900
MARGIN = 40
BG = (9, 13, 22)
PANEL = (20, 27, 41)
INK = (236, 240, 248)
MUTED = (146, 158, 180)
RED = (255, 82, 82)
AMBER = (255, 193, 70)
_SANS = {False: ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", os.path.expanduser("~/Library/Fonts/DejaVuSans.ttf"),
                 "/System/Library/Fonts/Supplemental/Arial.ttf"],
         True: ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                os.path.expanduser("~/Library/Fonts/DejaVuSans-Bold.ttf"),
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]}
_MONO = ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", os.path.expanduser("~/Library/Fonts/DejaVuSansMono.ttf"),
         "/System/Library/Fonts/Menlo.ttc"]


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = False, mono: bool = False):
    env = os.environ.get("THREATMAP_FONT_BOLD" if bold else "THREATMAP_FONT", "")
    for path in ([] if mono else [env]) + (_MONO if mono else _SANS[bold]):
        if path and os.path.exists(path):
            return ImageFont.truetype(path, size * S)
    return ImageFont.load_default(size * S)


def _text(draw: ImageDraw.ImageDraw, xy, text: str, size: int, fill=INK, bold=False, mono=False, anchor="la"):
    draw.text((xy[0] * S, xy[1] * S), text, font=_font(size, bold, mono), fill=fill, anchor=anchor)


def _width(text: str, size: int, bold=False) -> float:
    return _font(size, bold).getlength(text) / S


def _rect(draw, box, fill=None, outline=None, radius=0, width=1):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle((x0 * S, y0 * S, x1 * S, y1 * S), radius=radius * S, fill=fill, outline=outline,
                           width=width * S)


def _wrap(text: str, size: int, width: float, bold=False) -> list[str]:
    for chars in range(max(10, int(width / (size * 0.5))), 9, -1):
        lines = textwrap.wrap(text, chars)
        if all(_width(line, size, bold) <= width for line in lines):
            return lines
    return textwrap.wrap(text, 10)


def _draw_sketch(image: Image.Image, draw, box, alert) -> None:
    x0, y0, x1, y1 = box
    _rect(draw, box, fill=(13, 19, 31), outline=(44, 55, 76), radius=12, width=1)
    centre = (alert.latitude_deg, alert.longitude_deg)
    span_km = max(alert.semi_major_km * 1.5, 25.0)
    city_km = haversine_km(centre, CITY_LATLON)
    if city_km < 80:
        span_km = max(span_km, city_km + 10)
    px_per_km = min(x1 - x0, y1 - y0) / 2 / span_km
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    k_lat = 111.32
    k_lon = 111.32 * math.cos(math.radians(centre[0]))

    def to_px(lat: float, lon: float) -> tuple[float, float]:
        return cx + (lon - centre[1]) * k_lon * px_per_km, cy - (lat - centre[0]) * k_lat * px_per_km

    bearing = math.radians(compass_bearing(alert))
    outline = []
    for step in range(96):
        t = math.tau * step / 96
        along, across = alert.semi_major_km * math.cos(t), alert.semi_minor_km * math.sin(t)
        north = along * math.cos(bearing) - across * math.sin(bearing)
        east = along * math.sin(bearing) + across * math.cos(bearing)
        outline.append(((cx + east * px_per_km) * S, (cy - north * px_per_km) * S))
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon(outline, fill=(255, 82, 82, 70))
    image.alpha_composite(layer)
    draw.line(outline + [outline[0]], fill=RED, width=3 * S)
    nearest = min(_places(), key=lambda p: haversine_km(centre, (p[1], p[2])))
    shown = [p for p in _places() if p[3] or p is nearest]
    taken: list[tuple[float, float]] = []
    for name, lat, lon, _ in sorted(shown, key=lambda p: (p[0] != "Чернігів", p is not nearest,
                                                         haversine_km(centre, (p[1], p[2])))):
        px, py = to_px(lat, lon)
        if any(abs(px - tx) < 90 and abs(py - ty) < 18 for tx, ty in taken):
            continue
        taken.append((px, py))
        if x0 + 8 < px < x1 - 80 and y0 + 50 < py < y1 - 30:
            city = name == "Чернігів"
            r = 6 if city else 4
            draw.ellipse(((px - r) * S, (py - r) * S, (px + r) * S, (py + r) * S), fill=INK if city else MUTED)
            _text(draw, (px + 8, py - 2), name, 15 if city else 13, fill=INK if city else MUTED, bold=city,
                  anchor="ls")
    draw.line(((cx - 6) * S, cy * S, (cx + 6) * S, cy * S), fill=AMBER, width=2 * S)
    draw.line((cx * S, (cy - 6) * S, cx * S, (cy + 6) * S), fill=AMBER, width=2 * S)
    bar_km = 10 if span_km < 60 else 50
    bx, by = x0 + 16, y1 - 18
    draw.line((bx * S, by * S, (bx + bar_km * px_per_km) * S, by * S), fill=INK, width=2 * S)
    _text(draw, (bx, by - 6), f"{bar_km} км", 13, fill=INK, anchor="ls")
    draw.line(((x1 - 20) * S, (y0 + 44) * S, (x1 - 20) * S, (y0 + 16) * S), fill=MUTED, width=2 * S)
    draw.polygon([((x1 - 26) * S, (y0 + 24) * S), ((x1 - 20) * S, (y0 + 12) * S), ((x1 - 14) * S, (y0 + 24) * S)],
                 fill=MUTED)
    _text(draw, (x1 - 30, y0 + 30), "Пн", 13, fill=MUTED, anchor="rs")


def _draw_bit_strip(draw, top: float, bits: str) -> float:
    half = math.ceil(len(bits) / 2)
    for row, chunk in enumerate((bits[:half], bits[half:])):
        _text(draw, (W / 2, top + row * 22), chunk, 13, fill=MUTED, mono=True, anchor="mt")
    return top + 2 * 22


def render_card(alert: camf.CamfAlert, bits: str) -> bytes:
    height = 1400
    image = Image.new("RGBA", (W * S, height * S), BG)
    draw = ImageDraw.Draw(image)

    _text(draw, (MARGIN, 30), "Galileo · без інтернету", 26, fill=MUTED, bold=True, anchor="lt")
    badge = "симуляція"
    bw = _width(badge, 15, True) + 26
    _rect(draw, (W - MARGIN - bw, 28, W - MARGIN, 60), fill=(70, 50, 10), outline=AMBER, radius=16, width=2)
    _text(draw, (W - MARGIN - bw / 2, 44), badge, 15, fill=AMBER, bold=True, anchor="mm")

    _text(draw, (MARGIN, 96), hazard_uk(alert).upper(), 52, fill=RED, bold=True, anchor="lt")
    when = alert.onset_utc.astimezone(KYIV).strftime("%H:%M") if alert.onset_utc else "?"
    _text(draw, (MARGIN, 166), f"з {when} · {centre_description(alert.latitude_deg, alert.longitude_deg)}",
          20, fill=INK, anchor="lt")

    _rect(draw, (MARGIN, 214, W - MARGIN, 300), fill=(150, 28, 34), radius=14)
    _text(draw, (W / 2, 257), instruction_uk(alert, short=True).upper(), 44, fill=INK, bold=True, anchor="mm")

    map_top = 330
    _draw_sketch(image, draw, (MARGIN, map_top, W - MARGIN, map_top + 760), alert)

    y: float = map_top + 760 + 34
    _text(draw, (W / 2, y), "усе повідомлення — 122 біти", 18, fill=INK, bold=True, anchor="mt")
    y = _draw_bit_strip(draw, y + 34, bits)
    footer = y + 18
    _text(draw, (W / 2, footer), f"формат EWSS CAMF 1.2 · {SIMULATION_LABEL}", 13, fill=MUTED, anchor="mt")
    height = int(footer + 40)
    image = image.crop((0, 0, W * S, height * S)).resize((W, height), Image.Resampling.LANCZOS).convert("RGB")
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
