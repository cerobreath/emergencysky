from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR
from .geo import haversine_km

_RULES = [
    ("ського", "ський"), ("ського", "ське"), ("ському", "ський"), ("ському", "ське"), ("ським", "ський"),
    ("ським", "ське"), ("цького", "цький"), ("цького", "цьке"),
    ("ого", "е"), ("ого", "ий"), ("ому", "е"), ("ому", "ий"), ("им", "е"), ("ім", "е"),
    ("ої", "а"), ("ій", "а"), ("ою", "а"), ("ьої", "я"),
    ("ками", "ки"), ("ами", "и"), ("ями", "і"),
    ("ова", "ів"), ("ову", "ів"), ("ові", "ів"), ("овом", "ів"), ("ева", "ів"), ("еві", "ів"), ("евом", "ів"),
    ("єва", "їв"), ("єві", "їв"), ("єву", "їв"), ("євом", "їв"),
    ("оля", "іль"), ("олі", "іль"), ("олем", "іль"), ("еня", "інь"), ("еню", "інь"), ("ені", "інь"), ("енем", "інь"),
    ("ьця", "ець"), ("ьцю", "ець"), ("ьці", "ець"), ("ьцем", "ець"), ("ця", "ець"), ("цю", "ець"), ("цем", "ець"),
    ("ці", "ка"), ("зі", "га"), ("сі", "ха"), ("ра", "ер"), ("ру", "ер"),
    ("ок", "ки"), ("ок", "ка"), ("ів", "и"), ("ів", "і"), ("ах", "и"), ("ях", "і"), ("ах", "і"), ("ам", "и"),
    ("ям", "і"), ("ею", "я"), ("ею", "ь"), ("ом", ""), ("ем", ""), ("ем", "ь"),
    ("и", "а"), ("і", "я"), ("і", "а"), ("і", ""), ("і", "ь"), ("у", "а"), ("ю", "я"), ("ю", "ь"),
    ("а", ""), ("а", "е"), ("у", ""), ("я", "ь"), ("я", ""), ("ові", ""), ("еві", ""), ("", "и"), ("", "і"),
    ("я", "й"), ("ен", "ни"), ("ям", "я"), ("ей", "і"), ("еї", "ея"),
]
_RANK = {"city": 0, "town": 1, "village": 2, "hamlet": 3}
_OUTSIDE_MONITORING_AREA = re.compile(r"київ|києв|киев|житомир", re.I)
STOP = {"азс", "ланцет", "ту", "шахед", "реактивний", "балістика", "бандероль", "увага", "уважно", "обережно",
        "зараз", "далі", "новий", "нові", "ще", "все", "всі", "пара", "мінус", "почули", "чисто", "район"}


@dataclass(frozen=True)
class Place:
    name: str
    name_ru: str | None
    kind: str
    area: str
    lat: float | None
    lon: float | None
    mentions: int
    pid: int = -1

    @property
    def in_oblast(self) -> bool:
        return self.kind.startswith("НП:") or "Чернігівська" in self.area

    @property
    def outside_monitoring_area(self) -> bool:
        if self.in_oblast or "анклав" in self.kind:
            return False
        return bool(_OUTSIDE_MONITORING_AREA.search(f"{self.name} {self.kind} {self.area}"))

    @property
    def rank(self) -> int:
        k = self.kind.split(":")[-1]
        return _RANK.get(k, 4)

    @property
    def latlon(self) -> tuple[float, float] | None:
        return (self.lat, self.lon) if self.lat is not None and self.lon is not None else None


def _key(s: str) -> str:
    return s.lower().replace("’", "'").replace("ʼ", "'").strip()


def lemmas(word: str) -> list[str]:
    w = word.lower()
    out = [w]
    for a, b in _RULES:
        if w.endswith(a) and len(w) - len(a) >= 2:
            out.append(w[: len(w) - len(a)] + b)
    return out


def phrase_lemmas(phrase: str, limit: int = 400) -> list[str]:
    cands = [""]
    for w in phrase.split():
        parts = w.split("-")
        if len(parts) > 1:
            ls = ["-".join(p.lower() for p in parts[:-1]) + "-" + x for x in lemmas(parts[-1])]
            ls.append("-".join(lemmas(p)[1] if len(lemmas(p)) > 1 else p.lower() for p in parts))
        else:
            ls = lemmas(w)
        cands = [(c + " " + x).strip() for c in cands for x in ls][:limit]
    return cands


class Gazetteer:
    def __init__(self, path: Path | None = None):
        path = path or DATA_DIR / "gazetteer.csv"
        self.by_variant: dict[str, list[Place]] = {}
        self.by_name: dict[str, list[Place]] = {}
        self.by_pid: dict[int, Place] = {}
        with open(path, encoding="utf-8") as f:
            for i, row in enumerate(csv.DictReader(f)):
                p = Place(
                    name=row["name_norm"],
                    name_ru=row["name_ru"] or None,
                    kind=row["type"],
                    area=row["oblast_raion"],
                    lat=float(row["lat"]) if row["lat"] else None,
                    lon=float(row["lon"]) if row["lon"] else None,
                    mentions=int(row["mentions"] or 0),
                    pid=i,
                )
                self.by_pid[i] = p
                self.by_name.setdefault(_key(p.name), []).append(p)
                base = _key(p.name.split(" (")[0])
                if base != _key(p.name):
                    self.by_name.setdefault(base, []).append(p)
                for v in row["variants"].split("|"):
                    v = _key(v)
                    if v:
                        self.by_variant.setdefault(v, []).append(p)

    def candidates(self, surface: str) -> list[Place]:
        s = _key(surface)
        if not s or s in STOP:
            return []
        if s in self.by_variant:
            return self._dedup(self.by_variant[s])
        if s in self.by_name:
            return self._dedup(self.by_name[s])
        for lem in phrase_lemmas(s):
            if lem in self.by_name:
                return self._dedup(self.by_name[lem])
            if lem in self.by_variant:
                return self._dedup(self.by_variant[lem])
        return []

    def with_homonyms(self, cands: list[Place]) -> list[Place]:
        return self._dedup(cands + [q for p in cands for q in self.by_name.get(_key(p.name), [])])

    @staticmethod
    def _dedup(ps: list[Place]) -> list[Place]:
        seen, out = set(), []
        for p in ps:
            k = (p.name, p.lat, p.lon)
            if k not in seen:
                seen.add(k)
                out.append(p)
        return out

    def resolve(self, surface: str, near: tuple[float, float] | None = None) -> tuple[Place | None, bool]:
        cands = self.candidates(surface)
        if not cands:
            return None, False
        if len(cands) == 1:
            return cands[0], False

        def score(p: Place):
            dist = haversine_km(near, p.latlon) if (near and p.latlon) else 0.0
            return (0 if p.in_oblast else 1, dist if near else 0.0, p.rank, -p.mentions)

        ranked = sorted(cands, key=score)
        best = ranked[0]
        alt = [p for p in ranked[1:] if p.in_oblast == best.in_oblast and p.rank == best.rank]
        return best, bool(alt) and near is None


@lru_cache(maxsize=1)
def default_gazetteer() -> Gazetteer:
    return Gazetteer()
