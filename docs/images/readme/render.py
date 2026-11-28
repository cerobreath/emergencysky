import base64
import io
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "app/threatmap/src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.camf import Hazard, Instructions, encode, from_track, to_bitstring
from threatmap.galileo_card import field_slices

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

FONT_DIRS = [Path(p) for p in os.environ.get(
    "FONT_DIRS", "/mnt/c/Windows/Fonts:/mnt/c/Users/cerobreath/AppData/Local/Microsoft/Windows/Fonts:~/.local/share/fonts"
).split(":")]
FONTS = {
    "eu": ("e-Ukraine-Regular.otf", 400),
    "eum": ("e-Ukraine-Medium.otf", 500),
    "euh": ("e-UkraineHead-Medium.otf", 500),
    "mono": ("JetBrainsMonoNerdFont-Regular.ttf", 400),
    "monob": ("JetBrainsMonoNerdFont-Bold.ttf", 700),
}
FALLBACK = {
    "eu": "system-ui,sans-serif", "eum": "system-ui,sans-serif", "euh": "system-ui,sans-serif",
    "mono": "ui-monospace,monospace", "monob": "ui-monospace,monospace",
}
REDUCED = "@media (prefers-reduced-motion:reduce){*{animation:none!important}}"

THEMES = {
    "dark": {"ink": "#E6DCC3", "muted": "#A8A090", "faint": "#4A463C", "hair": "#34312A", "red": "#E7484C",
             "zone": "#E7484C", "zone_opacity": 0.10},
    "light": {"ink": "#1A1914", "muted": "#5C584D", "faint": "#BDB6A4", "hair": "#D3CCBA", "red": "#CC434E",
              "zone": "#CC434E", "zone_opacity": 0.09},
}


def font_face(key: str, chars: str) -> str:
    file, weight = FONTS[key]
    path = next((d.expanduser() / file for d in FONT_DIRS if (d.expanduser() / file).is_file()), None)
    if path is None:
        raise FileNotFoundError(f"{file} not found in FONT_DIRS")
    font = TTFont(path)
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["kern", "liga", "tnum"]
    subsetter = subset.Subsetter(options)
    subsetter.populate(text=chars)
    subsetter.subset(font)
    buffer = io.BytesIO()
    font.flavor = "woff2"
    font.save(buffer)
    data = base64.b64encode(buffer.getvalue()).decode()
    return f"@font-face{{font-family:'{key}';src:url(data:font/woff2;base64,{data}) format('woff2');font-weight:{weight}}}"


class Canvas:
    def __init__(self, width, height, label):
        self.width, self.height, self.label = width, height, label
        self.parts, self.styles, self.used = [], [], {}

    def add(self, markup):
        self.parts.append(markup)

    def css(self, rules):
        self.styles.append(rules)

    def text(self, x, y, value, size, fill, font="eu", anchor="start", cls=None, extra=""):
        self.used[font] = self.used.get(font, "") + value
        klass = f' class="{cls}"' if cls else ""
        self.add(f'<text{klass} x="{x}" y="{y}" font-family="\'{font}\',{FALLBACK[font]}" font-size="{size}" '
                 f'fill="{fill}" text-anchor="{anchor}"{extra}>{value}</text>')

    def brackets(self, x, y, w, h, colour, arm=10, weight=1.5, cls=None):
        klass = f' class="{cls}"' if cls else ""
        d = (f"M{x} {y + arm} V{y} H{x + arm} M{x + w - arm} {y} H{x + w} V{y + arm} "
             f"M{x + w} {y + h - arm} V{y + h} H{x + w - arm} M{x + arm} {y + h} H{x} V{y + h - arm}")
        self.add(f'<path{klass} d="{d}" stroke="{colour}" stroke-width="{weight}"/>')

    def render(self):
        faces = "".join(font_face(key, "".join(sorted(set(chars)))) for key, chars in self.used.items())
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" width="{self.width}" '
                f'height="{self.height}" fill="none" role="img" aria-label="{self.label}">\n<title>{self.label}</title>\n'
                f'<style>{faces}{"".join(self.styles)}{REDUCED}</style>\n' + "\n".join(self.parts) + "\n</svg>\n")


def synthetic_bits() -> str:
    reference = datetime(2030, 1, 16, 10, 15, tzinfo=UTC)
    alert, _ = from_track(lat=51.62, lon=31.20, semi_major_km=20, semi_minor_km=8, azimuth_deg=-60,
                          onset_utc=reference, duration_min=30, reference_utc=reference,
                          hazard=Hazard.CBRNE_AIR_STRIKE, instructions=Instructions(primary=3))
    return to_bitstring(encode(alert))


def pipeline(t):
    c = Canvas(880, 300, "How a warning is made: sources, parse and track, warning zone and the decision per address "
                         "with GHSL population; then the Telegram bot, the Android app with Galileo OSNMA, and a simulated "
                         "Galileo EWSS message; after an explosion, Copernicus Sentinel-1 and Sentinel-3 confirmation goes to the bot")
    w, h, gap = 196, 104, 32
    xs = [i * (w + gap) for i in range(4)]
    row2, bus = 196, 150
    c.css(".flow{stroke-dasharray:4 6;animation:flow 1.2s linear infinite}@keyframes flow{to{stroke-dashoffset:-20}}")

    def card(x, y, title, lines, tag=None):
        c.add(f'<rect x="{x + 0.5}" y="{y + 0.5}" width="{w - 1}" height="{h - 1}" stroke="{t["hair"]}"/>')
        c.brackets(x + 0.75, y + 0.75, w - 1.5, h - 1.5, t["ink"], arm=8, weight=1.5)
        c.text(x + 18, y + 40, title, 16, t["ink"], font="euh")
        if tag:
            c.text(x + w - 14, y + 19, tag, 10.5, t["muted"], font="mono", anchor="end")
        for i, line in enumerate(lines):
            c.text(x + 18, y + 65 + 19 * i, line, 13, t["muted"])

    card(xs[0], 0, "Sources", ["Channels and chats", "you configure"])
    card(xs[1], 0, "Parse and track", ["Rules, LLM optional", "position, course, speed"])
    card(xs[2], 0, "Warning zone", ["Next 15 minutes", "calibrated to 90%"])
    card(xs[3], 0, "Per address", ["In the zone, ETA", "within your tier"], "GHSL")
    card(xs[0], row2, "Confirmation", ["Sentinel-1 radar change", "Sentinel-3 fire"], "Copernicus")
    card(xs[1], row2, "Telegram bot", ["One loud warning", "then silent updates"])
    card(xs[2], row2, "Android app", ["Decides on the phone", "checks GNSS spoofing"], "OSNMA")
    card(xs[3], row2, "Galileo EWSS", ["Same warning in", "122 bits, simulated"], "Galileo")

    def head(x, y, direction):
        shape = f"M{x} {y} l-7 -4 v8 z" if direction == "right" else f"M{x} {y} l-4 -7 h8 z"
        c.add(f'<path d="{shape}" fill="{t["ink"]}"/>')

    for i in range(3):
        c.add(f'<line class="flow" x1="{xs[i] + w}" y1="{h / 2}" x2="{xs[i + 1] - 6}" y2="{h / 2}" stroke="{t["ink"]}" stroke-width="1.2"/>')
        head(xs[i + 1], h / 2, "right")
    mid = [x + w / 2 for x in xs]
    c.add(f'<path class="flow" d="M{mid[3]} {h} V{bus} H{mid[1]}" stroke="{t["ink"]}" stroke-width="1.2"/>')
    for x in mid[1:]:
        c.add(f'<line class="flow" x1="{x}" y1="{bus}" x2="{x}" y2="{row2 - 6}" stroke="{t["ink"]}" stroke-width="1.2"/>')
        head(x, row2, "down")
    c.add(f'<line class="flow" x1="{xs[0] + w}" y1="{row2 + h / 2}" x2="{xs[1] - 6}" y2="{row2 + h / 2}" stroke="{t["ink"]}" stroke-width="1.2"/>')
    head(xs[1], row2 + h / 2, "right")
    return c.render()


def camf(t):
    bits = synthetic_bits()
    fields = field_slices(bits)
    c = Canvas(880, 168, "One warning in 122 bits: the Galileo EWSS Common Alert Message Format payload of the synthetic "
                         "raid, split into its 18 fields, with hazard, onset, instructions, position and the ellipse marked")
    gap, top, cell_h = 4.0, 64, 30
    pitch = (880 - gap * (len(fields) - 1)) / len(bits)
    cell_w = pitch - 1.4
    c.css(".bit{animation:on 6s linear infinite backwards}@keyframes on{0%,55%{opacity:1}58%,100%{opacity:.2}}"
          ".scan{animation:scan 6s linear infinite}"
          "@keyframes scan{0%{transform:translateX(0);opacity:0}4%{opacity:1}55%{transform:translateX(878px);opacity:1}57%,100%{opacity:0}}")
    c.text(0, 22, "One warning, 122 bits", 17, t["ink"], font="euh")
    c.text(0, 44, "Galileo EWSS Common Alert Message Format, Issue 1.2 · encoded by app/camf", 13, t["muted"])
    x, spans = 0.0, {}
    for code, _name, start, value in fields:
        x0 = x
        for offset, bit in enumerate(value):
            delay = (start + offset) / len(bits) * 3.3
            fill = t["ink"] if bit == "1" else t["faint"]
            c.add(f'<rect class="bit" style="animation-delay:{delay:.2f}s" x="{x:.2f}" y="{top}" width="{cell_w:.2f}" '
                  f'height="{cell_h}" fill="{fill}"/>')
            x += pitch
        spans[code] = (x0, x - 1.4)
        x += gap
    spans["A14"] = (spans["A14"][0], spans["A16"][1])
    names = {"A4": "hazard", "A7": "onset", "A11": "instructions", "A12": "latitude", "A13": "longitude", "A14": "ellipse"}
    for code, name in names.items():
        x0, x1 = spans[code]
        y = top + cell_h + 10
        c.add(f'<path d="M{x0:.1f} {y} v6 H{x1:.1f} v-6" stroke="{t["muted"]}" stroke-width="1"/>')
        c.text(round((x0 + x1) / 2, 1), y + 26, name, 13, t["muted"], anchor="middle")
    c.add(f'<rect class="scan" x="0" y="{top - 6}" width="2" height="{cell_h + 12}" fill="{t["ink"]}"/>')
    return c.render()


def logo(theme):
    source = (ROOT / "docs/brand" / ("emergencysky-logo-night.svg" if theme == "dark" else "emergencysky-logo-day.svg")).read_text()
    return re.sub(r'<rect x="-8" y="-8" width="378" height="80" fill="#[0-9A-Fa-f]{6}"/>', "", source, count=1)


def main():
    for theme, palette in THEMES.items():
        for name, build in {"pipeline": pipeline, "camf": camf}.items():
            (HERE / f"{name}-{theme}.svg").write_text(build(palette), encoding="utf-8")
        (HERE / f"logo-{theme}.svg").write_text(logo(theme), encoding="utf-8")


if __name__ == "__main__":
    main()
