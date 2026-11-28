from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, StrEnum
from typing import Literal

Provenance = Literal["stated", "computed", "prior"]


@dataclass
class Valued[T: float | str]:
    value: T | None = None
    source: Provenance | None = None

    @property
    def known(self) -> bool:
        return self.value is not None

    def __str__(self) -> str:
        return "?" if self.value is None else str(self.value)


@dataclass
class RawMessage:
    source: str
    msg_id: int
    ts: int
    text: str
    reply_to: int | None = None
    edited_ts: int | None = None
    author: str | None = None
    received_ts: int | None = None
    via: str | None = None

    @property
    def key(self) -> str:
        return f"{self.source}:{self.msg_id}"


class _StringEnum(StrEnum):
    __str__ = Enum.__str__
    __format__ = Enum.__format__


class MessageKind(_StringEnum):
    TRACK_UPDATE = "track_update"
    OUTCOME = "outcome"
    ALL_CLEAR = "all_clear"
    LAUNCH = "launch"
    OFFICIAL_ALERT = "official_alert"
    CHATTER = "chatter"
    JUNK = "junk"


class PlaceRole(_StringEnum):
    AT = "at"
    FROM = "from"
    TO = "to"
    VIA = "via"
    ADDRESSEE = "addressee"


class TargetStatus(_StringEnum):
    MOVING = "moving"
    CIRCLING = "circling"
    LOST = "lost"
    SHOT_DOWN = "shot_down"
    HIT = "hit"
    LEFT_AREA = "left_area"
    UNKNOWN = "unknown"


class ExplosionStatus(_StringEnum):
    UNCLEAR = "unclear"
    SHOT_DOWN = "shot_down"
    HIT = "hit"


@dataclass
class PlaceRef:
    raw: str
    role: PlaceRole
    name: str | None = None
    lat: float | None = None
    lon: float | None = None
    kind: str | None = None
    alternatives: list[str] = field(default_factory=list)
    ambiguous: bool = False

    @property
    def located(self) -> bool:
        return self.lat is not None and self.lon is not None


@dataclass
class TargetObs:
    type_candidates: list[str] = field(default_factory=list)
    type_evidence: str | None = None
    count: int | None = None
    places: list[PlaceRef] = field(default_factory=list)
    status: TargetStatus = TargetStatus.MOVING
    speed_kmh: Valued[float | str] = field(default_factory=Valued)
    altitude: Valued[float | str] = field(default_factory=Valued)
    method: str | None = None
    hedge: bool = False
    city_threat_explicit: bool = False
    text_time: str | None = None

    def places_with(self, *roles: PlaceRole) -> list[PlaceRef]:
        return [p for p in self.places if p.role in roles]


@dataclass
class ParseResult:
    msg: RawMessage
    kind: MessageKind
    targets: list[TargetObs] = field(default_factory=list)
    explosion: ExplosionStatus | None = None
    city_threat_explicit: bool = False
    city_all_clear: bool = False
    shelter_call: bool = False
    hedge: bool = False
    official: dict | None = None
    explosion_where: str | None = None
    parser: str = "rules"

    @property
    def by_llm(self) -> bool:
        return self.parser.startswith("llm")
    drop_reason: str | None = None
