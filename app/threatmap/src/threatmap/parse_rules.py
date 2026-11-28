from __future__ import annotations

import re

from .config import CITY_NAME
from .gazetteer import Gazetteer, default_gazetteer
from .models import (
    ExplosionStatus,
    MessageKind,
    ParseResult,
    PlaceRef,
    PlaceRole,
    RawMessage,
    TargetObs,
    TargetStatus,
    Valued,
)
from .taxonomy import Taxonomy, default_taxonomy
from .textnorm import normalize

_ROLE_PATTERNS: list[tuple[PlaceRole, re.Pattern]] = [
    (PlaceRole.FROM, re.compile(r"(?:\bз|\bіз|\bзі|\bвід|з боку|зі сторони|з напрямку)\s*$", re.I)),
    (PlaceRole.VIA, re.compile(r"(?:\bповз|\bчерез|облітає|облітають|пролітає біля)\s*$", re.I)),
    (PlaceRole.AT, re.compile(r"(?:\bбіля|в районі|у районі|в р-ні|\bнад|\bпоруч з|\bпоблизу|\bпід|районі|\bу|\bв)\s*$", re.I)),
    (PlaceRole.TO, re.compile(
        r"(?:\bна|\bдо|в бік|у бік|в сторону|у сторону|курсом на|курс на|вектором на|напрямок|в напрямку|"
        r"в район|у район|на район|далі на|ціль на|йде на|летить на|летять на|рух на)\s*$", re.I)),
]
_ADDRESSEE_AFTER = re.compile(r"^\W{0,3}(?:\w+\W+){0,2}?(уважно|обережно|увага|будьте|взяти до уваги|в укриття|сховайтесь)", re.I)

_SHOT = re.compile(r"(\bмінус|\bзбили|\bзбито|\bзбив\b|є збиття|\bзбиття|зарізали|порішав|знешкод|\bсбит|\bдобили|приземлили|"
                   r"вичьоркуєм|вичеркуєм|\bто наш\b|\bзнищен|(?<!\w)[-−–]\s*\d+(?!\w)|"
                   r"\bнема(?:є)?\s+його\b|\bйого\s+(?:вже\s+)?нема(?:є)?\b)", re.I)
_HIT = re.compile(r"(\bприліт|прильот|влучан|\bвпала\b|\bвпав\b|\bпадіння|є влучання|долетів|\bвлучив|"
                  r"\bпошкодж|\bзагоріл|\bзайнял)", re.I)
_LOST = re.compile(r"(не фіксу|не фікс\b|зник|потєряш|загубил|вже нема|нема його|більше не фікс|без подальш\w* фіксац|"
                   r"не спостерігається|більш[е]? нема|відбій по ць|вже не літає)", re.I)
_LEFT = re.compile(r"(вийшов на|вилітає на|вилетів на|пішов на|вилітати на|улітає на|відлетів)", re.I)
_CIRCLE = re.compile(r"(кружля|маневру)", re.I)
_EXPLOSION = re.compile(r"(вибух|\bпочули\b|\bчули\b|ну ви чули|бахнуло|гучно було)", re.I)
_FORECAST_LOUD = re.compile(r"(буде гучно|може бути гучно|можуть бути вибухи)", re.I)
_HEDGE = re.compile(r"(ймовірно|попередньо|можливо|може бути|не факт|орієнтовно|скоріш за все|мабуть|схоже)", re.I)
_ACOUSTIC = re.compile(r"(акустич|акустика|\bчутно\b|\bзвук|гуде)", re.I)
_VISUAL = re.compile(r"(візуальн|\bбачили\b|\bвидно\b)", re.I)
_RADAR = re.compile(r"(локаційн|фіксується|фіксуються|на радар)", re.I)
_TIME = re.compile(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b")
_SPEED = re.compile(r"(?:\bшв\.?|швидк(?:ість|ості|істю))\s*(?:в районі|близько|~|до|біля)?\s*(менше|більше)?\s*(\d{2,4})", re.I)
_ALT_NUM = re.compile(r"висот\w*\s*(?:менше|до|близько|~)?\s*(\d+(?:[.,]\d+)?)\s*(км|м\b|метр)", re.I)
_ALT_LOW = re.compile(r"(дуже низько|низько|на низьких висотах|низьколіт)", re.I)
_SHELTER = re.compile(r"(сховал|в укриття|коридор|чернігівчата.{0,20}(безпечних|сховай))", re.I)
_CITY_THREAT = re.compile(
    r"((?:\bна|в бік|у бік|в сторону|курсом на|вектором на|\bдо|напрямок)\s+(?:м\.\s*)?Черніг\w*|"
    r"в районі? Черніг\w*|\bна Че\b|напрямок Че\b|над містом|над Черніговом|Чернігів\w*\s+(?:та район\s+)?[-–]?\s*взяти до уваги|"
    r"Чернігів\w*,?\s+(?:уважно|обережно))",
    re.I,
)
_CITY_NEG = re.compile(
    r"((?:немає|нема|без|не летить|не летіло|відсутн)\W+(?:\w+\W+){0,5}?(?:на |в бік )?Черніг|"
    r"прямого вектора|прямої загрози для міста немає|чисто по місту|по місту чисто|"
    r"Черніг\w*\W+(?:\w+\W+){0,2}?(?:немає|нема)\b|"
    r"Черніг\w*\s*[-–:]?\s*(?:поки\s+)?(?:чисто|без загроз))",
    re.I,
)
_OBLAST_CLEAR = re.compile(r"(по області (?:поки |наразі )?чисто|по області без|чисто по області|^\W*(?:чисто|без загроз[и]?)\W*$)", re.I)
_LAUNCH = re.compile(r"(\bпуск|\bпуски|вихід балістики|вихід ракет|зліт)", re.I)
_OFFICIAL = re.compile(r"(повітряна тривога|відбій повітряної тривоги|відбій тривоги)", re.I)
_PIECE_SPLIT = re.compile(
    r"(?:\n+|(?<!звич\.)(?<!розвід\.)(?<=[.!?;])\s+|,\s+(?=(?:другий|інший|інші|ще|новий|нові|ця|цей|той|та|\+?\d+\s|пара|1\s)))",
    re.I,
)
_COUNT_WORDS = {"пара": 2, "обидва": 2, "обидві": 2, "двоє": 2, "троє": 3, "два": 2, "дві": 2, "три": 3,
                "чотири": 4, "п'ять": 5, "десяток": 10}
_PLIAIN_PISTON = re.compile(r"\bзвичайн\w*\b", re.I)

_CAPW = r"[А-ЯІЇЄҐ][а-яіїєґА-ЯІЇЄҐ']*(?:-[А-ЯІЇЄҐа-яіїєґ][а-яіїєґА-ЯІЇЄҐ']*)*"
_ABBR = r"(?:[А-ЯІЇЄҐ]\.\s?[А-ЯІЇЄҐ]\.?|[А-ЯІЇЄҐ]-[А-ЯІЇЄҐ](?![а-яіїєґ])|ТЕЦ|ЗАЗ|КСК|ЛД|МК)"
_PHRASE = rf"(?:{_ABBR}|{_CAPW}(?:\s+{_CAPW})?)"
_PLACE_GROUP = re.compile(rf"{_PHRASE}(?:\s*/\s*{_PHRASE})*")
_LOWER_AFTER_PREP = re.compile(
    r"(?:\bна|\bдо|\bз|\bвід|\bбіля|\bповз|\bнад|в районі|у районі|\bв|\bу)\s+"
    r"([а-яіїєґ][а-яіїєґ'\-]{3,}(?:\s*[/,]\s*[а-яіїєґ][а-яіїєґ'\-]{3,})*)", re.I
)
_STOP_LEAD = {w.lower() for w in ("На", "До", "З", "Із", "Від", "Біля", "Повз", "Над", "В", "У", "Через", "Далі", "Ще",
                                  "Новий", "Нові", "Реактивний", "Реактивні", "Звичайний", "Звичайні", "Дрон", "Дрони",
                                  "Шахед", "Бандероль", "Балістика", "Підлітає", "Пролітає", "Залітає", "Над", "Курс",
                                  "Всі", "Пара", "Верхній", "Другий", "Інший", "Також", "Загально", "Увага", "Мінус")}
_KYIV = re.compile(r"(Київ|Києв|Киев|Київщин)", re.I)
_CITY_POS_BEFORE = re.compile(r"(над|в районі|у районі|біля|поблизу|околиц\w*)\s*$", re.I)
_LIST_JOIN = re.compile(r"^\s*(?:/|,|та|і|й|або|чи)\s*$", re.I)
_OFFICIAL_DISTRICT = re.compile(r"([А-ЯІЇЄҐ][а-яіїєґ'\-]+(?:-[А-ЯІЇЄҐ][а-яіїєґ'\-]+)? район)")
_NOT_PLACE_CAPS = {"Реактивний", "Реактивні", "Новий", "Нові", "Ще", "Далі", "Дрон", "Дрони", "Шахед", "Балістика",
                   "Бандероль", "Пара", "Всі", "Все", "Увага", "Обережно", "Уважно", "Зараз", "Поки", "Без", "По",
                   "На", "Від", "Біля", "Повз", "Над", "Верхній", "Другий", "Інший", "Цей", "Ця", "Той",
                   "Мінус", "Почули", "Буде", "Можливо", "Ймовірно", "Попередньо", "Загально", "Також", "Звичайний",
                   "Звичайні", "Підлітає", "Пролітає", "Залітає", "Летить", "Йде", "Курс", "Акустично", "Візуально"}


def _context_role(prefix: str) -> PlaceRole | None:
    tail = prefix[-24:]
    for role, pat in _ROLE_PATTERNS:
        if pat.search(tail):
            return role
    return None


class RuleParser:
    def __init__(self, gaz: Gazetteer | None = None, tax: Taxonomy | None = None):
        self.gaz = gaz or default_gazetteer()
        self.tax = tax or default_taxonomy()

    def _places(self, seg: str) -> list[PlaceRef]:
        found: list[tuple[int, int, str, list[str]]] = []
        for m in _PLACE_GROUP.finditer(seg):
            start, group = m.start(), m.group(0)
            if self.gaz.candidates(group):
                found.append((start, m.end(), group, [group]))
                continue
            while True:
                first = re.match(r"(\S+)\s+", group)
                if first and first.group(1).lower() in _STOP_LEAD:
                    start += first.end()
                    group = group[first.end():]
                    continue
                break
            if group.lower() in _STOP_LEAD:
                continue
            parts = []
            for p in (x.strip() for x in group.split("/")):
                if p and not self.gaz.candidates(p) and "-" in p:
                    parts += p.split("-")
                elif p:
                    parts.append(p)
            parts = [p for p in parts if p and p not in _NOT_PLACE_CAPS]
            resolved = [p for p in parts if self.gaz.candidates(p)]
            if not resolved:
                tail = [p.split()[-1] for p in parts if " " in p]
                resolved = [t for t in tail if self.gaz.candidates(t)]
            if resolved:
                found.append((start, m.end(), group, resolved))
        taken = [(s, e) for s, e, _, _ in found]
        for m in _LOWER_AFTER_PREP.finditer(seg):
            for part in re.finditer(r"[а-яіїєґ][а-яіїєґ'\-]{3,}", m.group(1), re.I):
                s, e = m.start(1) + part.start(), m.start(1) + part.end()
                if any(a <= s < b for a, b in taken):
                    continue
                cands = self.gaz.candidates(part.group())
                if cands and max(c.mentions for c in cands) >= 20:
                    found.append((s, e, part.group(), [part.group()]))
        found.sort()
        kyiv_seg = bool(_KYIV.search(seg)) and not re.search(r"Черніг", seg)
        out: list[PlaceRef] = []
        prev_end = None
        for s, e, _raw, parts in found:
            prefix = seg[:s]
            role = _context_role(prefix)
            if out and prev_end is not None and _LIST_JOIN.match(seg[prev_end:s]):
                role = out[-1].role
            if role is None:
                role = PlaceRole.AT
            prev_end = e
            if _ADDRESSEE_AFTER.search(seg[e:e + 40]) and role in (PlaceRole.AT,):
                role = PlaceRole.ADDRESSEE
            for place_part in parts:
                ref = self._ref(place_part, role)
                if kyiv_seg and ref.kind and "Чернігів" in (ref.kind + " " + (ref.name or "")) and ref.name != CITY_NAME:
                    continue
                if ref.name == CITY_NAME and ref.role == PlaceRole.AT:
                    if not (_CITY_POS_BEFORE.search(seg[max(0, s - 16):s]) or re.match(r"\s+на\s+[А-ЯІЇЄҐ]", seg[e:])):
                        ref.role = PlaceRole.ADDRESSEE
                out.append(ref)
        return out

    def _ref(self, raw: str, role: PlaceRole) -> PlaceRef:
        place, ambiguous = self.gaz.resolve(raw)
        ref = PlaceRef(raw=raw, role=role, ambiguous=ambiguous)
        if place is None:
            return ref
        ref.name = place.name
        ref.kind = place.kind
        ref.lat, ref.lon = place.lat, place.lon
        return ref

    def _types(self, seg: str) -> list[str]:
        ids = [m.type_id for m in self.tax.find(seg)]
        if _PLIAIN_PISTON.search(seg) and "звичайн" in seg.lower():
            ids.append("shahed")
        return self.tax.resolve(ids)

    @staticmethod
    def _count(seg: str) -> int | None:
        s = seg.lower()
        m = re.search(r"(?:^|\s|\+)(\d{1,2})\s*(?:х\s*)?(?:од\.?\s*)?(?:[а-яіїєґ]+\s+){0,1}?"
                      r"(реактив|дрон|шахед|шахід|бандерол|ракет|балістик|звичайн|ціл|бпла|невстановлен|гербер|каб)", s)
        if m:
            return int(m.group(1))
        m = re.search(r"(?:їх|всього|загалом|до)\s+(\d{1,2})\b", s)
        if m:
            return int(m.group(1))
        m = re.match(r"\s*\+(\d{1,2})\b", s)
        if m:
            return int(m.group(1))
        for w, n in _COUNT_WORDS.items():
            if re.search(rf"\b{w}\b", s):
                return n
        return None

    @staticmethod
    def _status(seg: str) -> TargetStatus:
        if _SHOT.search(seg):
            return TargetStatus.SHOT_DOWN
        if _HIT.search(seg):
            return TargetStatus.HIT
        if _LOST.search(seg):
            return TargetStatus.LOST
        if _LEFT.search(seg):
            return TargetStatus.LEFT_AREA
        if _CIRCLE.search(seg):
            return TargetStatus.CIRCLING
        return TargetStatus.MOVING

    @staticmethod
    def _speed(seg: str) -> Valued[float | str]:
        m = _SPEED.search(seg)
        if not m:
            return Valued()
        v = int(m.group(2))
        if m.group(1):
            return Valued(("<" if m.group(1).lower() == "менше" else ">") + str(v), "stated")
        return Valued(float(v), "stated")

    @staticmethod
    def _altitude(seg: str) -> Valued[float | str]:
        m = _ALT_NUM.search(seg)
        if m:
            v = float(m.group(1).replace(",", "."))
            return Valued(v * 1000 if m.group(2).lower() == "км" else v, "stated")
        if _ALT_LOW.search(seg):
            return Valued("low", "stated")
        return Valued()

    @staticmethod
    def _method(seg: str) -> str | None:
        if _ACOUSTIC.search(seg):
            return "acoustic"
        if _VISUAL.search(seg):
            return "visual"
        if _RADAR.search(seg):
            return "radar"
        return None

    def parse(self, msg: RawMessage) -> ParseResult:
        text = normalize(msg.text)
        res = ParseResult(msg=msg, kind=MessageKind.CHATTER)
        if not text:
            res.kind = MessageKind.JUNK
            return res

        if _OFFICIAL.search(text) and re.search(r"район|область", text, re.I):
            res.kind = MessageKind.OFFICIAL_ALERT
            first = text.split("\n")[0]
            d = _OFFICIAL_DISTRICT.search(first)
            lvl = re.search(r"(жовтий|червоний)\s+рівень", first, re.I)
            thr = re.search(r":\s*([^()\n]+?)\s*(?:\(|$)", first)
            res.official = {
                "district": d.group(1) if d else None,
                "active": not re.search(r"відбій", first, re.I),
                "level": lvl.group(1).lower() if lvl else None,
                "threat": thr.group(1).strip() if thr and lvl else None,
            }
            return res

        res.hedge = bool(_HEDGE.search(text))
        res.shelter_call = bool(_SHELTER.search(text))
        neg = bool(_CITY_NEG.search(text))
        res.city_all_clear = neg
        res.city_threat_explicit = (bool(_CITY_THREAT.search(text)) or res.shelter_call) and not neg

        if _EXPLOSION.search(text) and not _FORECAST_LOUD.search(text):
            if _SHOT.search(text):
                res.explosion = ExplosionStatus.SHOT_DOWN
            elif _HIT.search(text):
                res.explosion = ExplosionStatus.HIT
            else:
                res.explosion = ExplosionStatus.UNCLEAR
        elif _HIT.search(text):
            res.explosion = ExplosionStatus.HIT

        msg_types = self._types(text)
        lines = [line for line in text.split("\n") if line.strip()]
        starters = sum(1 for line in lines if self._types(line) or re.match(r"\s*(\+|\d+\s|ще\b|новий|інший|другий)", line, re.I))
        body = text if starters >= 2 else " ".join(line.strip() for line in lines)
        for seg in (s.strip() for s in _PIECE_SPLIT.split(body)):
            if not seg:
                continue
            types = self._types(seg)
            places = self._places(seg)
            status = self._status(seg)
            speed, alt = self._speed(seg), self._altitude(seg)
            if not (types or places or status != TargetStatus.MOVING or speed.known or alt.known):
                continue
            t = TargetObs(
                type_candidates=types or ([] if not places else list(msg_types)),
                type_evidence="text" if types else ("context" if msg_types and places else None),
                count=self._count(seg),
                places=places,
                status=status,
                speed_kmh=speed,
                altitude=alt,
                method=self._method(seg),
                hedge=bool(_HEDGE.search(seg)),
                city_threat_explicit=bool(_CITY_THREAT.search(seg)) and not _CITY_NEG.search(seg),
            )
            tm = _TIME.search(seg)
            t.text_time = f"{int(tm.group(1)):02d}:{tm.group(2)}" if tm else None
            res.targets.append(t)
        res.targets = _merge_fragments(res.targets)

        resolved_places = [self.gaz.resolve(p.name or p.raw)[0] for t in res.targets for p in t.places]
        if resolved_places and all(place and place.outside_monitoring_area for place in resolved_places):
            return ParseResult(msg=msg, kind=MessageKind.CHATTER, drop_reason="outside_monitoring_area")

        if _OBLAST_CLEAR.search(text) and not any(t.places for t in res.targets):
            res.kind = MessageKind.ALL_CLEAR
        elif res.explosion or any(t.status in (TargetStatus.SHOT_DOWN, TargetStatus.HIT) for t in res.targets):
            res.kind = MessageKind.OUTCOME
        elif res.targets and any(t.places or t.type_candidates for t in res.targets):
            res.kind = MessageKind.TRACK_UPDATE
        elif _LAUNCH.search(text):
            res.kind = MessageKind.LAUNCH
        elif res.targets:
            res.kind = MessageKind.TRACK_UPDATE
        if res.city_all_clear and res.kind == MessageKind.CHATTER:
            res.kind = MessageKind.ALL_CLEAR
        return res


def _merge_fragments(targets: list[TargetObs]) -> list[TargetObs]:
    out: list[TargetObs] = []
    for t in targets:
        if out:
            p = out[-1]
            attr_only = not t.type_candidates and not t.places and t.status == TargetStatus.MOVING
            complementary = (
                (p.type_evidence != "text" and t.type_evidence == "text" and not t.places and p.places)
                or (p.type_candidates and not p.places and not t.type_candidates and t.places)
            )
            if attr_only or complementary:
                if p.type_evidence != "text" and t.type_evidence == "text":
                    p.type_candidates, p.type_evidence = t.type_candidates, t.type_evidence
                p.places += t.places
                p.count = p.count or t.count
                p.speed_kmh = p.speed_kmh if p.speed_kmh.known else t.speed_kmh
                p.altitude = p.altitude if p.altitude.known else t.altitude
                p.method = p.method or t.method
                p.hedge |= t.hedge
                p.city_threat_explicit |= t.city_threat_explicit
                p.text_time = p.text_time or t.text_time
                if p.status == TargetStatus.MOVING:
                    p.status = t.status
                continue
        out.append(t)
    return out


def city_place_names() -> set[str]:
    return {CITY_NAME}
