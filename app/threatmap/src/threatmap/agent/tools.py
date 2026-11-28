from __future__ import annotations

import ast
import json
import math
import operator
import re
from dataclasses import dataclass, field
from typing import NotRequired, TypedDict

from ..config import CITY_LATLON, NEAR_RING_KM, is_channel, is_group, source_profile
from ..gazetteer import Gazetteer, Place
from ..geo import ORIGINS, bearing_deg, dist_to_city_km, from_direction_ru, haversine_km
from ..models import RawMessage
from ..taxonomy import Taxonomy
from .state import CLEAR_OTHER_SOURCE_S, MapState, Position, bearing_name, km_to_rings, point_in_rings

OBLAST_BUFFER_KM = 25.0
MAX_CALC_LEN = 300

_S = {"type": "string"}
_NS = {"type": ["string", "null"]}
_I = {"type": "integer"}
_B = {"type": "boolean"}
_POS = {"type": "object", "description": "Позиція: place (place_id) | between (2 place_id) | offset (напрямок від place_id) | "
        "area (район/область/сторона міста текстом) | unknown",
        "properties": {"kind": {"type": "string", "enum": ["place", "between", "offset", "area", "unknown"]},
                       "place": _NS, "place2": _NS, "direction": _NS, "area": _NS},
        "required": ["kind"]}
_VALUES = {"type": "object", "description": "Лише сказане в тексті", "properties": {
    "speed_kmh": {"type": ["number", "null"]}, "altitude_m": {"type": ["number", "string", "null"]}}}
_ORIGIN = {"type": ["string", "null"], "description": "звідки летить, коли сказано лише область/країну: bryansk («з Брянської»), "
           "kursk («з Курської»), sumy («від Сумщини»), belarus («з Білорусі»), kyiv («з Київщини»)"}
_TYPES = {"type": "array", "items": _S, "description": "id типів зі списку; [] якщо невідомо"}
_ROUTE = {"type": ["array", "null"], "items": _S, "description": "ПОТІК: дрони розтягнуті по маршруту («15 на маршруті "
          "Городня–Тупичів–Хмільниця», «змійкою від X до Y», «ланцюжком від X, передовий біля Y»). place_id місць по "
          "порядку: звідки → куди, 2–8 місць; count — скільки на маршруті. [] — потоку більше немає"}
ROUTE_MAX = 8
_BOOM = re.compile(r"вибух|\bбах|бахнул|\bпочули\b|\bчули\b|гучно|приліт|прильот|влучан|\bвпа(?:в|ла)\b|збил|збит|"
                   r"збиття|\bмінус\b|детонац|хлопок|спрацювал|робота ппо|ппо працю|explosion", re.I)
_FORECAST = re.compile(r"(?:буде|може бути|можуть бути|можливо буде)\s+(?:гучно\w*|вибух\w*)", re.I)
GROUP_NO_THREAT = "загрозу місту з самої групи не ставлю (записано як confirm): чекай слова каналу"


def _fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required}}}


TOOLS = [
    _fn("geocode", "Знайти місце, якого немає в списку місць проходу. Повертає до 5 кандидатів з place_id.",
        {"name": _S, "near": _NS}, ["name"]),
    _fn("nearest_places", "Села навколо місця", {"place": _S, "r_km": {"type": "number"}}, ["place"]),
    _fn("measure", "Відстань (км) і азимут між двома place_id", {"a": _S, "b": _S}, ["a", "b"]),
    _fn("to_city", "Відстань до Чернігова, кільце, сторона світу", {"place": _S}, ["place"]),
    _fn("calc", "Обчислити формулу (арифметика, math.*). Не для координат.", {"expr": _S}, ["expr"]),
    _fn("map", "Повний поточний стан карти: усі активні цілі, загроза місту, вибухи, нотатки", {}, []),
    _fn("track", "Усі точки, джерела й повідомлення цілі", {"track": _S}, ["track"]),
    _fn("messages", "Пошук повідомлень до 24 год назад", {"source": _NS, "since_min": _I, "contains": _NS}, []),
    _fn("weapon_info", "Типові швидкість/висота типу (апріорі, не факт)", {"type": _S}, ["type"]),
    _fn("create_track", "Нова ціль", {"types": _TYPES, "type_conf": {"type": "string", "enum": ["named", "inferred"]},
                                      "count": {"type": ["integer", "null"]},
                                      "status": {"type": "string", "enum": ["moving", "circling", "lost"]},
                                      "position": _POS, "dest": _NS, "origin": _ORIGIN, "values": _VALUES,
                                      "route": _ROUTE, "city_threat": _B, "msg": _S, "why": _S},
        ["types", "status", "position", "msg", "why"]),
    _fn("observe", "Прив'язати повідомлення до цілі. role: position (нова точка) | confirm (без зсуву) | city_threat "
        "(ціль загрожує Чернігову: червона на карті, доки не знімеш) | no_city_threat (зняти загрозу: пролетіла, "
        "віддаляється, «Чернігів чисто») | lost («не фіксується»)",
        {"track": _S, "msg": _S, "role": {"type": "string", "enum": ["position", "confirm", "city_threat",
                                                                      "no_city_threat", "lost"]},
         "position": _POS, "why": _S}, ["track", "msg", "role", "why"]),
    _fn("update_track", "Змінити тип, кількість, куди летить, сказані швидкість/висоту. speed_reliable=false — "
        "порахована кодом швидкість неправдоподібна для цього типу (на карті стане «?»)",
        {"track": _S, "types": _TYPES, "type_conf": {"type": "string", "enum": ["named", "inferred"]},
         "count": {"type": ["integer", "null"]}, "dest": _NS, "origin": _ORIGIN, "values": _VALUES,
         "route": _ROUTE, "speed_reliable": _B, "msg": _S, "why": _S}, ["track", "msg", "why"]),
    _fn("merge_tracks", "Це одна й та сама ціль", {"keep": _S, "drop": _S, "msg": _S, "why": _S},
        ["keep", "drop", "msg", "why"]),
    _fn("split_track", "Ціль розділилась на n («одну збили, інша летить», «+1»)",
        {"track": _S, "n": _I, "msg": _S, "why": _S}, ["track", "n", "msg", "why"]),
    _fn("close_track", "Закрити ціль", {"track": _S, "reason": {"type": "string", "enum": [
        "left_area", "shot_down", "hit", "outcome_unknown", "all_clear", "duplicate", "error"]}, "msg": _S, "why": _S},
        ["track", "reason", "msg", "why"]),
    _fn("city_event", "Загроза місту без місця цілі («балістика на Чернігів», «сховались!») або її зняття",
        {"kind": {"type": "string", "enum": ["threat", "clear"]}, "msg": _S, "why": _S}, ["kind", "msg", "why"]),
    _fn("report_explosion", "Вибух/збиття/приліт. where: city (Чернігів) | oblast | elsewhere",
        {"where": {"type": "string", "enum": ["city", "oblast", "elsewhere"]},
         "status": {"type": "string", "enum": ["unclear", "shot_down", "hit"]}, "hedged": _B, "quote": _S, "msg": _S},
        ["where", "status", "quote", "msg"]),
    _fn("update_explosion", "Уточнити вибух (лише вперед: unclear -> shot_down/hit)",
        {"id": _I, "status": {"type": "string", "enum": ["shot_down", "hit"]}, "hedged": _B, "quote": _S, "msg": _S},
        ["id", "status", "quote", "msg"]),
    _fn("situation_add", "Не ціль: пуски, носії, «загроза балістики»",
        {"kind": _S, "region": _NS, "type_hint": _NS, "valid_min": _I, "msg": _S}, ["kind", "msg"]),
    _fn("propose_alert", "Запропонувати алерт місту (вирішує фільтр)", {"track": _S, "why": _S}, ["track", "why"]),
    _fn("note_add", "Нотатка/нагадування собі", {"text": _S, "ttl_min": _I, "remind_in_min": {"type": ["integer", "null"]},
                                                 "track": _NS}, ["text"]),
    _fn("note_done", "Нотатка більше не потрібна", {"id": _I}, ["id"]),
    _fn("retract", "Відкликати все, записане з цього повідомлення (видалене/виправлене)", {"msg": _S, "why": _S},
        ["msg", "why"]),
    _fn("finish", "Кінець проходу. ОБОВ'ЯЗКОВО. handled: що зроблено з кожним новим повідомленням",
        {"summary": _S, "handled": {"type": "array", "items": {"type": "object", "properties": {
            "msg": _S, "what": _S}, "required": ["msg", "what"]}}}, ["summary", "handled"]),
]
FINISH_ONLY = [t for t in TOOLS if t["function"]["name"] == "finish"]
WRITE_TOOLS = {"create_track", "observe", "update_track", "merge_tracks", "split_track", "close_track", "city_event",
               "report_explosion", "update_explosion", "situation_add", "propose_alert", "note_add", "note_done",
               "retract"}
SLOW_TOOLS = {"messages", "calc", "nearest_places"}


_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UN = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {n: getattr(math, n) for n in ("sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sqrt", "radians",
                                        "degrees", "hypot", "floor", "ceil", "log", "exp")}
_FUNCS.update(abs=abs, min=min, max=max, round=round)
_CONSTS = {"pi": math.pi, "e": math.e}


def calc(expr: str) -> float:
    if len(expr) > MAX_CALC_LEN:
        raise ValueError("вираз задовгий")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 10 or abs(a) > 1e6):
                raise ValueError("степінь завелика")
            return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UN:
            return _UN[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in _CONSTS:
            return _CONSTS[n.id]
        if (isinstance(n, ast.Call) and not n.keywords and len(n.args) <= 4
                and ((isinstance(n.func, ast.Name) and n.func.id in _FUNCS)
                     or (isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
                         and n.func.value.id == "math" and n.func.attr in _FUNCS))):
            name = n.func.id if isinstance(n.func, ast.Name) else n.func.attr
            return _FUNCS[name](*[ev(a) for a in n.args])
        raise ValueError(f"недозволено: {type(n).__name__}")

    v = ev(ast.parse(expr, mode="eval"))
    if not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)) or abs(v) > 1e12:
        raise ValueError("результат поза межами")
    return v


class ToolError(Exception):
    pass


class PlaceInfo(TypedDict):
    place: str
    name: str
    kind: str
    area: str | None
    km_to_city: NotRequired[float]
    no_coords: NotRequired[bool]


@dataclass
class Turn:
    state: MapState
    gaz: Gazetteer
    tax: Taxonomy
    now: int
    msgs: dict[str, RawMessage]
    lookup: dict[str, RawMessage]
    rings: list = field(default_factory=list)
    history: list[RawMessage] = field(default_factory=list)
    places: dict[str, Place] = field(default_factory=dict)
    ops: list[dict] = field(default_factory=list)
    tmp: dict[str, dict] = field(default_factory=dict)
    finished: dict | None = None
    fast: bool = False
    errors: int = 0
    tick: bool = False

    def issue(self, p: Place) -> str:
        pid = f"P{p.pid}"
        self.places[pid] = p
        return pid

    def place_info(self, p: Place) -> PlaceInfo:
        d: PlaceInfo = {"place": self.issue(p), "name": p.name, "kind": p.kind, "area": p.area or None}
        if p.latlon:
            d["km_to_city"] = round(dist_to_city_km(p.latlon), 1)
        else:
            d["no_coords"] = True
        return d

    @staticmethod
    def _values(values: dict | None) -> dict | None:
        out = {}
        for k, v in (values or {}).items():
            if v is None:
                continue
            if k == "altitude_m" and v == "low":
                out[k] = v
                continue
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                raise ToolError(f"{k}: лише число" + (' в метрах або "low" (низько, дуже низько)'
                                                      if k == "altitude_m" else " км/год")) from None
        return out or None

    def _place(self, pid) -> Place:
        if pid in self.places:
            return self.places[pid]
        cands = self.gaz.candidates(str(pid or ""))
        inside = [p for p in cands if p.in_oblast] or cands
        if len(inside) == 1:
            self.issue(inside[0])
            return inside[0]
        if inside:
            raise ToolError(f"{pid}: неоднозначно ({', '.join(self.place_info(p)['place'] + ' ' + p.area for p in inside[:5])}); "
                            "вибери place_id")
        raise ToolError(f"{pid}: такого місця не знайдено; position.kind=area з текстом")

    def _msg(self, ref, required=True) -> RawMessage | None:
        if ref in self.msgs:
            return self.msgs[ref]
        if not required or (self.tick and ref in (None, "", "tick")):
            return None
        raise ToolError(f"{ref}: можна посилатися лише на нові повідомлення цього проходу: {', '.join(self.msgs)}")

    def _track(self, ref):
        if ref in self.tmp:
            return ref
        try:
            tid = self.state.resolve(int(str(ref).lstrip("Tt")))
        except ValueError as error:
            raise ToolError(f"{ref}: невідомий id цілі") from error
        t = self.state.tracks.get(tid)
        if t is None:
            raise ToolError(f"T{tid}: такої цілі немає")
        if t.closed and t not in self.state.quiet_streams(self.now):
            raise ToolError(f"T{tid}: ціль закрита")
        return f"T{tid}"

    def _position(self, d: dict | None, m: RawMessage | None) -> Position | None:
        if not d:
            return None
        kind = d.get("kind", "unknown")
        if kind not in ("place", "between", "offset", "area", "unknown"):
            raise ToolError(f"position.kind {kind}: невідомий")
        pos = Position(kind=kind, direction=d.get("direction"), area=d.get("area"))
        if kind in ("place", "between", "offset"):
            pos.place = self._place(d.get("place"))
            if kind == "between":
                pos.place2 = self._place(d.get("place2"))
            if m and not self._named_in(pos.place, m) and not (pos.place2 and self._named_in(pos.place2, m)):
                raise ToolError(f"{pos.place.name}: цього місця немає в {m.key} чи його reply")
        pt = pos.point()
        if pt and self.rings and not point_in_rings(pt[0], pt[1], self.rings) \
                and km_to_rings(pt[0], pt[1], self.rings) > OBLAST_BUFFER_KM:
            raise ToolError(f"{pt[2]}: поза Чернігівщиною — на карту не ставимо (можна dest або area)")
        return pos

    def _dest(self, dest) -> str | None:
        if not dest:
            return None
        parts = dest
        if isinstance(dest, str) and dest.strip().startswith("["):
            try:
                parts = json.loads(dest)
            except ValueError:
                parts = dest
        if isinstance(parts, str):
            parts = [parts]
        def name(x: str) -> str:
            x = x.strip()
            if x[:1] == "P" and x[1:].isdigit() and int(x[1:]) in self.gaz.by_pid:
                return self.gaz.by_pid[int(x[1:])].name
            return self._place(x).name

        try:
            return "/".join(name(str(x)) for x in parts)[:60]
        except ToolError:
            return str(dest)[:60]

    def _named_in(self, p: Place, m: RawMessage) -> bool:
        texts = [m.text]
        parent = self.lookup.get(f"{m.source}:{m.reply_to}") if m.reply_to else None
        if parent:
            texts.append(parent.text)
        cands = {p.name.lower()} | {v for v, ps in self.gaz.by_variant.items() if p in ps}
        stems = {c[: max(4, len(c) - 3)] for c in cands if c}
        low = " ".join(texts).lower()
        if any(s and s in low for s in stems):
            return True
        words = re.findall(r"[^\W\d_]+", low)
        return any(_edit1(s, w[:k]) for s in stems if len(s) >= 5 for w in words
                   for k in (len(s) - 1, len(s), len(s) + 1) if len(w) >= k)

    def _route(self, route, m: RawMessage | None) -> list[tuple[float, float, str]] | None:
        if route is None:
            return None
        if isinstance(route, str):
            try:
                route = json.loads(route)
            except ValueError:
                route = [x for x in re.split(r"[,;]", route) if x.strip()]
        if not route:
            return []
        if not 2 <= len(route) <= ROUTE_MAX:
            raise ToolError(f"route: від 2 до {ROUTE_MAX} місць по порядку (звідки → куди)")
        out: list[tuple[float, float, str]] = []
        for pid in route:
            p = self._place(str(pid).strip())
            if p.lat is None or p.lon is None:
                raise ToolError(f"route: {p.name} без координат — пропусти його")
            if m and not self._named_in(p, m):
                raise ToolError(f"route: {p.name} немає в {m.key} чи його reply")
            if self.rings and not point_in_rings(p.lat, p.lon, self.rings) \
                    and km_to_rings(p.lat, p.lon, self.rings) > OBLAST_BUFFER_KM:
                raise ToolError(f"route: {p.name} поза Чернігівщиною — маршрут лише по області (далі — dest)")
            if not out or out[-1][2] != p.name:
                out.append((p.lat, p.lon, p.name))
        if len(out) < 2:
            raise ToolError("route: потрібно щонайменше 2 різні місця")
        return out

    def _types(self, types) -> list[str]:
        bad = [x for x in types or [] if x not in self.tax.types]
        if bad:
            raise ToolError(f"невідомі типи {bad}; дозволені лише id зі списку")
        return list(types or [])

    def _stage(self, op: dict) -> dict:
        self.ops.append(op)
        return {"ok": True, "staged": op["op"]}

    def run(self, name: str, args: dict) -> dict:
        if self.finished is not None:
            raise ToolError("прохід уже завершено")
        if self.fast and name in SLOW_TOOLS:
            raise ToolError(f"{name}: недоступно в швидкому режимі (черга)")
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            raise ToolError(f"{name}: такого інструмента немає")
        return fn(**args)

    def t_geocode(self, name: str, near: str | None = None) -> dict:
        cands = self.gaz.with_homonyms(self.gaz.candidates(name))
        ref = None
        if near and near in self.places:
            ref = self.places[near].latlon
        elif near:
            p, _ = self.gaz.resolve(near)
            ref = p.latlon if p else None
        if ref:
            cands = sorted(cands, key=lambda p: haversine_km(ref, p.latlon) if p.latlon else 1e9)
        return {"candidates": [self.place_info(p) for p in cands[:8]]} if cands else {"candidates": [], "note": "?"}

    def t_nearest_places(self, place: str, r_km: float = 10) -> dict:
        p = self._place(place)
        if not p.latlon:
            raise ToolError("у цього місця немає координат")
        near = sorted((haversine_km(p.latlon, q.latlon), q) for q in self.gaz.by_pid.values()
                      if q.latlon and q is not p and q.kind.startswith("НП") and haversine_km(p.latlon, q.latlon) <= min(r_km, 30))
        return {"places": [{**self.place_info(q), "km": round(d, 1)} for d, q in near[:10]]}

    def t_measure(self, a: str, b: str) -> dict:
        pa, pb = self._place(a), self._place(b)
        if not (pa.latlon and pb.latlon):
            raise ToolError("у місця немає координат")
        return {"km": round(haversine_km(pa.latlon, pb.latlon), 1), "bearing_deg": round(bearing_deg(pa.latlon, pb.latlon)),
                "direction": bearing_name(bearing_deg(pa.latlon, pb.latlon))}

    def t_to_city(self, place: str) -> dict:
        p = self._place(place)
        if not p.latlon:
            raise ToolError("у місця немає координат")
        d = dist_to_city_km(p.latlon)
        ring = "city" if d <= 3 else "near" if d <= NEAR_RING_KM else "mid" if d <= 40 else "far"
        return {"km": round(d, 1), "ring": ring, "from": from_direction_ru(p.latlon),
                "bearing_to_city": round(bearing_deg(p.latlon, CITY_LATLON))}

    def t_calc(self, expr: str) -> dict:
        try:
            return {"value": calc(expr), "note": "пораховано агентом: не для карти й алерту"}
        except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError) as e:
            raise ToolError(f"calc: {e}") from e

    def t_map(self) -> dict:
        from .prompt import state_block

        return {"map": state_block(self)}

    def t_track(self, track: str) -> dict:
        ref = self._track(track)
        if ref in self.tmp:
            return {"track": ref, "staged": self.tmp[ref]}
        t = self.state.tracks[int(ref[1:])]
        return {"track": ref, "types": t.type_candidates, "count": t.count, "status": t.status.value,
                "points": [{"t": _hhmm(p.ts), "place": p.place, "src": p.source, "msg": p.msg_key} for p in t.points[-12:]],
                "sources": {s: _hhmm(ts) for s, ts in t.source_hits.items()},
                "city_threat_by": {s: _hhmm(ts) for s, ts in t.city_threat_sources.items()},
                "route": [r[2] for r in t.route] or None, "dest": t.stated_to, "msgs": t.msg_keys[-15:]}

    def t_messages(self, source: str | None = None, since_min: int = 120, contains: str | None = None) -> dict:
        since = self.now - 60 * min(max(since_min or 120, 1), 24 * 60)
        out = [m for m in self.history if m.ts >= since and m.ts <= self.now and (not source or m.source == source)
               and (not contains or contains.lower() in m.text.lower())]
        return {"messages": [msg_dict(m, 200) for m in out[-20:]]}

    def t_weapon_info(self, type: str) -> dict:
        t = self.tax.types.get(type)
        if not t:
            raise ToolError("невідомий тип")
        card = {"name": t.name_uk, "class": t.cls, "speed_kmh_typical": t.speed_typical, "speed_kmh_max": t.speed_max,
                "altitude": t.altitude_typical, "radar_loss": t.radar_loss_risk, "sound": t.acoustic, "notes": t.notes,
                "slang": list(t.aliases)[:12]}
        return {"type": type, **{k: (v[:400] if isinstance(v, str) else v) for k, v in card.items() if v},
                "note": "апріорі з таксономії, не факт про цю ціль"}

    @staticmethod
    def _origin(origin: str | None) -> str | None:
        if origin and origin not in ORIGINS:
            raise ToolError(f"origin — одне з: {', '.join(ORIGINS)}")
        return origin or None

    def t_create_track(self, types, status, position, msg, why, type_conf=None, count=None, dest=None, values=None,
                       city_threat=False, origin=None, route=None) -> dict:
        m = self._msg(msg)
        pos = self._position(position, m)
        group = bool(city_threat) and m is not None and is_group(m.source)
        city_threat = city_threat and not group
        tmp = f"N{len(self.tmp) + 1}"
        op = {"op": "create", "tmp": tmp, "types": self._types(types), "type_conf": type_conf, "count": count,
              "status": status, "position": pos, "dest": self._dest(dest), "origin": self._origin(origin),
              "values": self._values(values), "route": self._route(route, m),
              "role": "city_threat" if city_threat else "position", "msg": msg, "why": why}
        self.tmp[tmp] = {"types": op["types"], "position": position}
        self._stage(op)
        return {"ok": True, "track": tmp, "note": "id тимчасовий до finish" + (f"; {GROUP_NO_THREAT}" if group else "")}

    def t_observe(self, track, msg, role, why, position=None) -> dict:
        m = self._msg(msg, required=role != "lost")
        if role == "city_threat" and m is not None and is_group(m.source):
            ref = self._track(track)
            return {**self._stage({"op": "observe", "track": ref, "msg": msg, "role": "confirm", "position": None,
                                   "why": why}), "note": GROUP_NO_THREAT}
        ref = self._track(track)
        pos = self._position(position, m) if role == "position" else None
        if role == "position" and pos is None:
            raise ToolError("role=position потребує position")
        out = self._stage({"op": "observe", "track": ref, "msg": msg, "role": role, "position": pos, "why": why})
        prev = self._preview(ref, pos, m)
        if prev:
            out["after"] = prev
        return out

    def _preview(self, ref: str, pos: Position | None, m: RawMessage | None) -> dict | None:
        if not (pos and m and ref.startswith("T")):
            return None
        t = self.state.tracks.get(int(ref[1:]))
        pt = pos.point()
        if not (t and t.last and pt) or pt[3] or (t.id, len(t.points) - 1) in self.state.zone_km:
            return None
        from ..geo import kinematics

        v, h = kinematics(t.last.latlon, t.last.ts, (pt[0], pt[1]), m.ts)
        km, dt = haversine_km(t.last.latlon, (pt[0], pt[1])), m.ts - t.last.ts
        if v is None or h is None:
            return {"speed_kmh": "?", "basis": f"{km:.0f} км за {dt / 60:.1f} хв — замало для швидкості"}
        limits = {x: f"{c.speed_typical}, max {c.speed_max}" for x in t.type_candidates
                  if (c := self.tax.types.get(x)) and (c.speed_typical or c.speed_max)}
        return {"speed_kmh": round(v), "heading_deg": round(h), "basis": f"{km:.0f} км за {dt / 60:.1f} хв",
                "types": t.type_candidates, **({"type_speed_kmh": limits} if limits else {}),
                "note": "у межах типу — залиш; явно поза межами — update_track(speed_reliable=false)"}

    def t_update_track(self, track, msg, why, types=None, type_conf=None, count=None, dest=None, values=None,
                       speed_reliable=None, origin=None, route=None) -> dict:
        m = self._msg(msg, required=speed_reliable is None or bool(types or count or dest or values or origin or route))
        ref = self._track(track)
        return self._stage({"op": "update", "track": ref, "types": self._types(types) if types else None,
                            "type_conf": type_conf, "count": count, "dest": self._dest(dest),
                            "origin": self._origin(origin), "route": self._route(route, m),
                            "values": self._values(values), "speed_reliable": speed_reliable, "msg": msg, "why": why})

    def t_merge_tracks(self, keep, drop, msg, why) -> dict:
        self._msg(msg)
        k, d = self._track(keep), self._track(drop)
        if k == d:
            raise ToolError("keep і drop однакові")
        return self._stage({"op": "merge", "keep": k, "drop": d, "msg": msg, "why": why})

    def t_split_track(self, track, n, msg, why) -> dict:
        self._msg(msg)
        ref = self._track(track)
        if not 2 <= n <= 10:
            raise ToolError("n від 2 до 10")
        tmp = f"S{len(self.ops) + 1}"
        self._stage({"op": "split", "track": ref, "n": n, "tmp": tmp, "msg": msg, "why": why})
        new = [f"{tmp}.{i + 1}" for i in range(n - 1)]
        for k in new:
            self.tmp[k] = {"split_of": ref}
        return {"ok": True, "new_tracks": new, "note": "нові id можна використовувати в цьому ж проході"}

    def t_close_track(self, track, reason, msg, why) -> dict:
        m = self._msg(msg, required=reason != "outcome_unknown")
        ref = self._track(track)
        if ref.startswith("T"):
            t = self.state.tracks[int(ref[1:])]
            if self.state.near_or_threat(t, self.now) and (m is None or not is_channel(m.source)) \
                    and reason not in ("duplicate", "error"):
                self._stage({"op": "lost", "track": ref, "msg": msg, "why": why})
                return {"ok": True, "staged": "lost", "note": "ціль біля міста/під загрозою: закриття лише за словом "
                        "каналу; позначено «пропала», лишається на карті"}
            if reason == "all_clear" and m is not None:
                others = [s for s, ts in t.source_hits.items() if s != m.source and is_channel(s)
                          and self.now - ts <= CLEAR_OTHER_SOURCE_S]
                if others:
                    raise ToolError(f"{ref} нещодавно оновлював {', '.join(others)}: «чисто» від {m.source} її не "
                                    "закриває")
        return self._stage({"op": "close", "track": ref, "reason": reason, "msg": msg, "why": why})

    def t_city_event(self, kind, msg, why) -> dict:
        m = self._msg(msg)
        if kind == "threat":
            assert m is not None
            if is_group(m.source):
                raise ToolError("одна група без каналу не ставить загрозу місту")
        return self._stage({"op": "city_event", "kind": kind, "msg": msg, "why": why})

    def t_report_explosion(self, where, status, quote, msg, hedged=True) -> dict:
        m = self._msg(msg)
        if where == "city":
            assert m is not None
            if not _BOOM.search(_FORECAST.sub(" ", m.text or "")):
                raise ToolError(f"{msg}: у тексті немає слова про вибух («вибух», «почули», «приліт», «збили», «гучно»…). "
                                "«Акустично», «акуст», «чути дрон», «гуде» — це звук дрона, тобто позиція цілі, не вибух")
        return self._stage({"op": "explosion", "where": where, "status": status, "hedged": hedged, "quote": quote,
                            "msg": msg})

    def t_update_explosion(self, id, status, quote, msg, hedged=True) -> dict:
        self._msg(msg)
        if not any(e.id == id for e in self.state.expl.events):
            raise ToolError(f"вибуху {id} немає")
        return self._stage({"op": "explosion_update", "id": id, "status": status, "hedged": hedged, "quote": quote,
                            "msg": msg})

    def t_situation_add(self, kind, msg, region=None, type_hint=None, valid_min=60) -> dict:
        self._msg(msg)
        return self._stage({"op": "situation", "kind": kind, "region": region, "type_hint": type_hint,
                            "valid_min": min(max(valid_min or 60, 5), 360), "msg": msg})

    def t_propose_alert(self, track, why) -> dict:
        ref = self._track(track)
        return self._stage({"op": "propose_alert", "track": ref, "why": why})

    def t_note_add(self, text, ttl_min=60, remind_in_min=None, track=None) -> dict:
        remind = self.now + 60 * min(max(remind_in_min, 1), 60) if remind_in_min else None
        return self._stage({"op": "note", "text": text, "ttl_min": ttl_min, "remind_at": remind,
                            "track": self._track(track) if track else None, "msgs": list(self.msgs)})

    def t_note_done(self, id) -> dict:
        if id not in self.state.notes:
            raise ToolError(f"нотатки {id} немає")
        return self._stage({"op": "note_done", "id": id})

    def t_retract(self, msg, why) -> dict:
        if msg not in self.msgs and msg not in self.lookup:
            raise ToolError(f"{msg}: невідоме повідомлення")
        return self._stage({"op": "retract", "msg": msg, "why": why})

    def t_finish(self, summary, handled) -> dict:
        missing = [k for k in self.msgs if not any(h.get("msg") == k for h in handled or [])]
        if missing:
            raise ToolError(f"у handled немає: {', '.join(missing)} — що з ними зроблено?")
        self.finished = {"summary": summary, "handled": handled}
        return {"ok": True}


def _edit1(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + (len(a) == len(b)):] == b[i + 1:]


def _hhmm(ts: int) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.fromtimestamp(ts, ZoneInfo("Europe/Kyiv")).strftime("%H:%M")


_INVISIBLE = dict.fromkeys(map(ord, "​‌‍⁠﻿‪‫‬‭‮⁦⁧⁨⁩"))


def msg_dict(m: RawMessage, limit: int | None = 300) -> dict:
    text = (m.text or "").translate(_INVISIBLE).strip()
    d = {"ref": m.key, "t": _hhmm(m.edited_ts or m.ts), "src": m.source, "source_kind": source_profile(m.source).kind.value}
    if m.author:
        d["author"] = m.author
    if m.reply_to:
        d["reply_to"] = f"{m.source}:{m.reply_to}"
    d["text"] = text[:limit] if limit else text
    return d


def dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)
