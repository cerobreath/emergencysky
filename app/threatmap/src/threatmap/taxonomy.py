from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR

_GENERIC = {"uav_unknown", "unknown", "missile_unknown", "fast_unknown", "cruise_unknown", "ballistic_unknown",
            "recon_unknown", "decoy_unknown"}
_FAMILY = {
    "uav_unknown": {"strike_uav_piston", "strike_uav_jet", "decoy", "recon_uav", "loitering_munition"},
    "missile_unknown": {"ballistic", "cruise_missile", "light_cruise_missile"},
    "fast_unknown": {"strike_uav_jet", "light_cruise_missile", "cruise_missile", "ballistic"},
    "cruise_unknown": {"cruise_missile"},
    "ballistic_unknown": {"ballistic"},
    "recon_unknown": {"recon_uav"},
    "decoy_unknown": {"decoy"},
    "unknown": None,
}
_RISKY = {"кр", "кр.", "град", "зала", "зали", "шах", "кар", "кулька", "кульки", "меш", "арта", "скид", "скиди", "стратеги"}


@dataclass(frozen=True)
class WeaponType:
    id: str
    name_uk: str
    name_ru: str
    cls: str
    speed_typical: str
    speed_max: str
    altitude_typical: str
    radar_loss_risk: str
    acoustic: str = ""
    notes: str = ""
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class TypeMatch:
    type_id: str
    start: int
    end: int
    alias: str


class Taxonomy:
    def __init__(self, path: Path | None = None):
        path = path or DATA_DIR / "weapon_taxonomy.csv"
        self.types: dict[str, WeaponType] = {}
        alias_map: dict[str, str] = {}
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                t = WeaponType(
                    id=row["canonical_id"],
                    name_uk=row["display_name_uk"],
                    name_ru=row["display_name_ru"],
                    cls=row["class"],
                    speed_typical=row["speed_kmh_typical"],
                    speed_max=row["speed_kmh_max"],
                    altitude_typical=row["altitude_typical"],
                    radar_loss_risk=row["radar_loss_risk"],
                    acoustic=row.get("acoustic_signature") or "",
                    notes=row.get("notes") or "",
                    aliases=tuple(a.strip() for a in row["aliases"].split("|") if a.strip()),
                )
                self.types[t.id] = t
                for a in row["aliases"].split("|"):
                    a = a.strip().lower().replace("«", "").replace("»", "")
                    if a and a not in alias_map:
                        alias_map[a] = t.id
        self.alias_map = alias_map
        aliases = sorted(alias_map, key=len, reverse=True)
        self._re = re.compile(
            r"(?<![a-zа-яіїєґ0-9'])(" + "|".join(re.escape(a) for a in aliases) + r")(?![a-zа-яіїєґ0-9'])",
            re.I,
        )

    def find(self, text: str) -> list[TypeMatch]:
        out = []
        for m in self._re.finditer(text):
            alias = m.group(1).lower()
            if alias in _RISKY and not m.group(1).isupper():
                zala_context = alias in {"зала", "зали"} and (
                    m.group(1)[0].isupper()
                    or re.search(r"дрон|бпла|розвід|развєд|летить|летять|заліта|проліта|курс", text, re.I)
                    or re.search(r"(?:\bна|\bдо|\bнад|\bбіля|\bповз|[ву] районі?)\s+[А-ЯІЇЄҐ]", text)
                )
                if not zala_context:
                    continue
            out.append(TypeMatch(self.alias_map[alias], m.start(), m.end(), alias))
        return out

    def resolve(self, ids: list[str]) -> list[str]:
        uniq = list(dict.fromkeys(ids))
        specific = [i for i in uniq if i not in _GENERIC]
        out = []
        for i in uniq:
            if i in _GENERIC:
                fam = _FAMILY.get(i)
                covered = any(fam is None or self.types[s].cls in fam for s in specific)
                if covered:
                    continue
            out.append(i)
        return out

    def cls(self, type_id: str) -> str | None:
        t = self.types.get(type_id)
        return t.cls if t else None

    def name_ru(self, type_id: str | None) -> str:
        if not type_id or type_id not in self.types:
            return "?"
        return self.types[type_id].name_ru

    def max_speed_kmh(self, type_id: str) -> float | None:
        if type_id in _GENERIC_UAV:
            return max(filter(None, (self.max_speed_kmh(x) for x in _JET_UAV)), default=None)
        t = self.types.get(type_id)
        if not t:
            return None
        for text in (t.speed_max, t.speed_typical):
            figures = [float(x) for x in re.findall(r"\d{2,5}", text or "") if 30 <= float(x) <= 12000]
            if figures:
                return max(figures)
        return None

    def prior_speed_kmh(self, type_id: str) -> float | None:
        t = self.types.get(type_id)
        if not t:
            return None
        m = re.search(r"\d{2,4}", t.speed_typical or "")
        return float(m.group()) if m else None


_GENERIC_UAV = ("uav_unknown",)
_JET_UAV = ("jet_shahed", "geran3", "geran4")


@lru_cache(maxsize=1)
def default_taxonomy() -> Taxonomy:
    return Taxonomy()
