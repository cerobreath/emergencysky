from __future__ import annotations

import re
from dataclasses import dataclass

from .gazetteer import Gazetteer, default_gazetteer
from .taxonomy import Taxonomy, default_taxonomy
from .textnorm import normalize, strip_emoji

_KEEP = re.compile(
    r"(летить|летять|літ|йде|ідуть|курс|напрям|вектор|далі|підліта|пролiта|пролітає|залітає|повз|біля|районі?|"
    r"кружля|маневр|звернув|розвернул|повернув|вийшов|вилітає|збили|збито|мінус|приліт|влучан|вибух|почули|гучно|"
    r"увага|уважно|обережно|сховал|укритт|коридор|тривог|відбій|чисто|не фікс|потєряш|зник|акустич|візуальн|"
    r"пуск|вихід|загроз|\+\d)",
    re.I,
)
_TIME = re.compile(r"\b([01]?\d|2[0-3])[:.][0-5]\d\b")
_NON_OBSERVATION = [
    ("planned_detonation", re.compile(
        r"планов\w*\s+(?:робот|підрив|знешкоджен)|вибухотехнік\w*.{0,100}(?:знешкоджуватим|підриватим)", re.I | re.S)),
    ("court_news", re.compile(r"\bзасудил|\bвирок|\bобвинувачен|кримінальн\w*\s+проваджен", re.I)),
    ("interview", re.compile(r"інтерв['’]ю|улюблен\w*\s+місто|\bфутболіст", re.I)),
    ("general_news", re.compile(
        r"окупаційн\w*\s+адміністраці|рух\s+транспорт\w*\s+буде\s+обмежен|"
        r"прикордонн\w*\s+груп|російськ\w*\s+пропагандист", re.I)),
]
_JUNK = [
    ("ad", re.compile(r"(реклам|замовити|прайс|\bгрн\b|₴|instagram|tiktok|розіграш|розигр|промокод|знижк)", re.I)),
    ("fundraising", re.compile(r"(збір|донат|monobank|send\.monobank|банка|номер картки|\b\d{4} \d{4} \d{4} \d{4}\b|реквізит)", re.I)),
    ("greeting", re.compile(r"^(доброго ранку|добрий ранок|на добраніч|добраніч|вечір добрий|ранку)\W*$", re.I)),
    ("reaction", re.compile(r"^(капець|жах|піздець|пздц|ого|оце так|хоч би|дякую|дякуємо)\W*$", re.I)),
]


@dataclass
class FilterResult:
    keep: bool
    reason: str
    text: str


class JunkFilter:
    def __init__(self, gaz: Gazetteer | None = None, tax: Taxonomy | None = None):
        self.gaz = gaz or default_gazetteer()
        self.tax = tax or default_taxonomy()

    def _has_place(self, text: str) -> bool:
        for w in re.findall(r"[А-ЯІЇЄҐ][а-яіїєґ'\-]{2,}", text):
            if self.gaz.candidates(w):
                return True
        return False

    def check(self, raw_text: str, source: str | None = None) -> FilterResult:
        text = normalize(raw_text)
        bare = strip_emoji(text).strip()
        if not bare:
            return FilterResult(False, "empty", text)
        if re.fullmatch(r"(https?://\S+\s*)+", bare):
            return FilterResult(False, "links_only", text)
        for reason, pattern in _NON_OBSERVATION:
            if pattern.search(bare):
                return FilterResult(False, reason, text)
        promo = next((r for r, p in _JUNK[:2] if p.search(bare)), None)
        if promo and len(bare) > 60:
            rest = "\n".join(
                line for line in text.split("\n")
                if not any(p.search(line) for _, p in _JUNK[:2]) and not re.search(r"https?://|t\.me/", line)
            ).strip()
            if rest and _KEEP.search(rest) and not any(p.search(rest) for _, p in _JUNK[:2]):
                return FilterResult(True, "mixed_promo_stripped", rest)
            return FilterResult(False, promo, text)
        if self.tax.find(text):
            return FilterResult(True, "type", text)
        if _KEEP.search(text):
            if len(text) < 400 or not any(p.search(text) for _, p in _JUNK[:2]):
                return FilterResult(True, "keyword", text)
        if _TIME.search(bare) and len(bare) < 80:
            return FilterResult(True, "time", text)
        if len(bare) < 160 and self._has_place(bare):
            return FilterResult(True, "place", text)
        for reason, pat in _JUNK:
            if pat.search(bare):
                return FilterResult(False, reason, text)
        if len(bare) > 400:
            return FilterResult(False, "long_post", text)
        return FilterResult(True, "doubt", text)
