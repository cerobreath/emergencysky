from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from math import cos, floor, isfinite, radians, sin, sqrt
from types import MappingProxyType
from typing import ClassVar, Self

from .tables import (
    ASSIGNED_COUNTRY_CODES,
    AXIS_LENGTHS_KM,
    AZIMUTH_STEP_DEG,
    DETAIL_FIELDS,
    FIELD_LAYOUT,
    HAZARD_CENTRE_OFFSETS_DEG,
    HAZARD_DETAIL_LAYOUTS,
    INSTRUCTIONS_A,
    INSTRUCTIONS_B,
    INSTRUCTIONS_C,
    LATITUDE_STEP_DEG,
    LONGITUDE_STEP_DEG,
    MAX_AXIS_KM,
    MEANINGFUL_BITS,
    MIN_AXIS_KM,
    PADDING_BITS,
    REFINED_AXIS_LENGTHS_KM,
    SECONDARY_BEARINGS_DEG,
    SECONDARY_SCALE_FACTORS,
    SIMULATION_PROVIDER_PLACEHOLDER,
    UKRAINE_COUNTRY_CODE,
    WGS84_EQUATORIAL_RADIUS_KM,
    WGS84_FLATTENING,
    Duration,
    Hazard,
    LibraryType,
    MessageType,
    Severity,
    SpecificSettingsType,
    Week,
)


@dataclass(frozen=True)
class Instructions:
    primary: int = 0
    secondary: int = 0

    @property
    def primary_text(self) -> str | None:
        code = _instruction_code(self.primary, INSTRUCTIONS_A, "primary instruction")
        return INSTRUCTIONS_A[code] if code else None

    @property
    def secondary_text(self) -> str | None:
        code = _instruction_code(self.secondary, INSTRUCTIONS_B, "secondary instruction")
        return INSTRUCTIONS_B[code] if code else None


@dataclass(frozen=True)
class NationalInstructions:
    value: int


@dataclass(frozen=True)
class RefinedEllipse:
    kind: ClassVar[SpecificSettingsType] = SpecificSettingsType.REFINED_ELLIPSE


@dataclass(frozen=True)
class HazardCentre:
    delta_latitude_deg: float
    delta_longitude_deg: float
    kind: ClassVar[SpecificSettingsType] = SpecificSettingsType.HAZARD_CENTRE


@dataclass(frozen=True)
class SecondaryEllipse:
    shift_factor: float
    scale_factor: float
    bearing_deg: float
    instruction: int
    kind: ClassVar[SpecificSettingsType] = SpecificSettingsType.SECONDARY_ELLIPSE


@dataclass(frozen=True)
class HazardDetails:
    values: Mapping[int, str | float]
    kind: ClassVar[SpecificSettingsType] = SpecificSettingsType.HAZARD_DETAILS

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", MappingProxyType(dict(self.values)))

    @classmethod
    def from_codes(cls, codes: Mapping[int, int]) -> Self:
        values = {}
        for number, code in codes.items():
            _integer(number, "D field number", 1, 36)
            definition = DETAIL_FIELDS[number]
            _integer(code, f"D{number} code", 0, (1 << definition.bits) - 1)
            value = definition.values[code]
            if value is None:
                raise ValueError(f"D{number} code {code} is reserved")
            values[number] = value
        return cls(values)


type SpecificSettings = RefinedEllipse | HazardCentre | SecondaryEllipse | HazardDetails


@dataclass(frozen=True, kw_only=True)
class CamfAlert:
    latitude_deg: float
    longitude_deg: float
    semi_major_km: float
    semi_minor_km: float
    azimuth_deg: float
    onset_utc: datetime | None
    reference_utc: datetime
    message_type: MessageType = MessageType.TEST
    country_code: int = UKRAINE_COUNTRY_CODE
    provider_id: int = SIMULATION_PROVIDER_PLACEHOLDER
    hazard: Hazard = Hazard.OTHER_TEST_ALERT
    severity: Severity = Severity.UNKNOWN
    duration: Duration = Duration.UNKNOWN
    library_type: LibraryType = LibraryType.INTERNATIONAL
    library_version: int = 1
    instructions: Instructions | NationalInstructions = field(default_factory=Instructions)
    specific_settings: SpecificSettings = field(default_factory=RefinedEllipse)
    unused_onset_week: Week = Week.CURRENT

    @property
    def is_spec_compliant_provider(self) -> bool:
        return False

    @property
    def specific_settings_type(self) -> SpecificSettingsType:
        return self.specific_settings.kind


def _integer(value: int, name: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer in [{minimum}, {maximum}]")
    return value


def _number(value: float, name: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number in [{minimum}, {maximum}]")
    if not isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a finite number in [{minimum}, {maximum}]")
    return value


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(UTC)


def _week_start(reference_utc: datetime) -> datetime:
    reference = _utc(reference_utc, "reference_utc")
    return reference.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=reference.weekday())


def _onset_codes(alert: CamfAlert) -> tuple[int, int]:
    start = _week_start(alert.reference_utc)
    if alert.onset_utc is None:
        return _integer(alert.unused_onset_week, "unused_onset_week", 0, 1), 0
    onset = _utc(alert.onset_utc, "onset_utc")
    minutes = (onset - start) // timedelta(minutes=1)
    if not 0 <= minutes < 2 * 10080:
        raise ValueError("onset_utc must be in the current or next Monday-based UTC week")
    week, minute = divmod(minutes, 10080)
    return week, minute + 1


def _instruction_code(code: int, table: tuple[str, ...], name: str) -> int:
    _integer(code, name, 0, 31)
    if code and table[code] == "reserved":
        raise ValueError(f"{name} code {code} is reserved")
    return code


def _instruction_bits(alert: CamfAlert) -> int:
    if alert.library_type == LibraryType.INTERNATIONAL:
        if not isinstance(alert.instructions, Instructions):
            raise ValueError("international library requires Instructions")
        primary = _instruction_code(alert.instructions.primary, INSTRUCTIONS_A, "primary instruction")
        secondary = _instruction_code(alert.instructions.secondary, INSTRUCTIONS_B, "secondary instruction")
        return primary << 5 | secondary
    if not isinstance(alert.instructions, NationalInstructions):
        raise ValueError("country/region library requires opaque NationalInstructions")
    return _integer(alert.instructions.value, "national instructions", 0, 1023)


def _nearest_index(value: float, choices: tuple[float, ...]) -> int:
    return min(range(len(choices)), key=lambda index: (abs(choices[index] - value), index))


def _linear_codes(value: float, minimum: float, step: float, maximum_code: int, refined: bool) -> tuple[int, int]:
    divisions = 8 if refined else 1
    combined = min(maximum_code * divisions, floor((value - minimum) / step * divisions + 0.5))
    return divmod(combined, divisions)


def _axis_codes(value: float, refined: bool) -> tuple[int, int]:
    minimum = MIN_AXIS_KM / 8 if refined else MIN_AXIS_KM
    _number(value, "semi-axis length [km]", minimum, MAX_AXIS_KM)
    if not refined:
        return _nearest_index(value, AXIS_LENGTHS_KM), 0
    return min(
        ((code, refinement) for code in range(32) for refinement in range(8)),
        key=lambda pair: (abs(REFINED_AXIS_LENGTHS_KM[pair[0]][pair[1]] - value), pair),
    )


def _cyclic_code(value: float, name: str, choices: tuple[float, ...], period: float) -> int:
    _number(value, name, -float("inf"), float("inf"))
    normalized = value % period
    return min(
        range(len(choices)),
        key=lambda code: (abs((normalized - choices[code] + period / 2) % period - period / 2), code),
    )


def _ellipse_codes(alert: CamfAlert) -> tuple[list[int], int]:
    _number(alert.latitude_deg, "latitude_deg", -90, 90)
    _number(alert.longitude_deg, "longitude_deg", -180, 180)
    refined = isinstance(alert.specific_settings, RefinedEllipse)
    major_code, major_refinement = _axis_codes(alert.semi_major_km, refined)
    minor_code, minor_refinement = _axis_codes(alert.semi_minor_km, refined)
    if alert.semi_major_km < alert.semi_minor_km:
        raise ValueError("semi_major_km must be at least semi_minor_km")
    latitude_code, latitude_refinement = _linear_codes(alert.latitude_deg, -90, LATITUDE_STEP_DEG, 65535, refined)
    longitude_code, longitude_refinement = _linear_codes(alert.longitude_deg, -180, LONGITUDE_STEP_DEG, 131071, refined)
    azimuth_code = _cyclic_code(
        alert.azimuth_deg, "azimuth_deg", tuple(-90 + code * AZIMUTH_STEP_DEG for code in range(64)), 180,
    )
    refinement_bits = (
        latitude_refinement << 12 | longitude_refinement << 9
        | major_refinement << 6 | minor_refinement << 3
    )
    return [latitude_code, longitude_code, major_code, minor_code, azimuth_code], refinement_bits


def _detail_layout(hazard: Hazard) -> tuple[int, ...]:
    if hazard not in HAZARD_DETAIL_LAYOUTS:
        raise ValueError(f"hazard {hazard!r} has no B4 layout in the specification")
    return HAZARD_DETAIL_LAYOUTS[hazard]


def _encode_details(settings: HazardDetails, hazard: Hazard) -> int:
    layout = _detail_layout(hazard)
    if any(isinstance(number, bool) or not isinstance(number, int) for number in settings.values):
        raise ValueError("B4 keys must be integer D field numbers")
    if set(settings.values) != set(layout):
        raise ValueError(f"B4 for this hazard requires exactly D fields {layout}")
    payload = 0
    used = 0
    for number in layout:
        definition = DETAIL_FIELDS[number]
        value = settings.values[number]
        if value is None or isinstance(value, bool) or value not in definition.values:
            raise ValueError(f"D{number} must be an assigned value from DETAIL_FIELDS[{number}].values")
        code = definition.values.index(value)
        payload = payload << definition.bits | code
        used += definition.bits
    return payload << (15 - used)


def _specific_settings_bits(alert: CamfAlert, refinement_bits: int) -> tuple[int, int]:
    settings = alert.specific_settings
    if isinstance(settings, RefinedEllipse):
        return settings.kind, refinement_bits
    if isinstance(settings, HazardCentre):
        latitude = _number(settings.delta_latitude_deg, "hazard delta latitude [deg]", -10, 10)
        longitude = _number(settings.delta_longitude_deg, "hazard delta longitude [deg]", -10, 10)
        latitude_code = _nearest_index(latitude, HAZARD_CENTRE_OFFSETS_DEG)
        longitude_code = _nearest_index(longitude, HAZARD_CENTRE_OFFSETS_DEG)
        return settings.kind, latitude_code << 8 | longitude_code << 1
    if isinstance(settings, SecondaryEllipse):
        shift = _number(settings.shift_factor, "secondary shift factor", 0, 3)
        scale = _number(settings.scale_factor, "secondary scale factor", 0.25, 2)
        shift_code = _nearest_index(shift, (0.0, 1.0, 2.0, 3.0))
        scale_code = _nearest_index(scale, SECONDARY_SCALE_FACTORS)
        bearing_code = _cyclic_code(settings.bearing_deg, "secondary bearing [deg]", SECONDARY_BEARINGS_DEG, 360)
        instruction = _instruction_code(settings.instruction, INSTRUCTIONS_C, "secondary ellipse instruction")
        if instruction == 0 and (
            alert.library_type != LibraryType.INTERNATIONAL
            or not isinstance(alert.instructions, Instructions)
            or alert.instructions.primary != 2
        ):
            raise ValueError("secondary evacuation requires international primary instruction IC-A-03 (code 2)")
        return settings.kind, shift_code << 13 | scale_code << 10 | bearing_code << 5 | instruction
    if isinstance(settings, HazardDetails):
        return settings.kind, _encode_details(settings, alert.hazard)
    raise ValueError("specific_settings must be RefinedEllipse, HazardCentre, SecondaryEllipse, or HazardDetails")


def encode(alert: CamfAlert) -> bytes:
    if not isinstance(alert, CamfAlert):
        raise TypeError("alert must be a CamfAlert")
    _integer(alert.message_type, "message_type", 0, 3)
    _integer(alert.country_code, "country_code", 0, 511)
    if alert.country_code not in ASSIGNED_COUNTRY_CODES:
        raise ValueError(f"country_code {alert.country_code} is reserved")
    _integer(alert.provider_id, "provider_id", 0, 31)
    _integer(alert.hazard, "hazard", 0, 113)
    _integer(alert.severity, "severity", 0, 3)
    _integer(alert.duration, "duration", 0, 3)
    _integer(alert.library_type, "library_type", 0, 1)
    _integer(alert.library_version, "library_version", 1, 8)
    week, minute = _onset_codes(alert)
    ellipse, refinement_bits = _ellipse_codes(alert)
    instruction_bits = _instruction_bits(alert)
    settings_type, settings_bits = _specific_settings_bits(alert, refinement_bits)
    values = [
        alert.message_type, alert.country_code, alert.provider_id, alert.hazard, alert.severity,
        week, minute, alert.duration, alert.library_type, alert.library_version - 1, instruction_bits,
        *ellipse, settings_type, settings_bits,
    ]
    payload = 0
    for value, (_, _, width) in zip(values, FIELD_LAYOUT, strict=True):
        payload = payload << width | int(value)
    return (payload << PADDING_BITS).to_bytes(16, "big")


def to_bitstring(payload: bytes | str) -> str:
    if isinstance(payload, str):
        if len(payload) != MEANINGFUL_BITS or set(payload) - {"0", "1"}:
            raise ValueError("CAMF bitstring must contain exactly 122 binary digits")
        return payload
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes or a 122-character binary string")
    if len(payload) != 16:
        raise ValueError("CAMF byte representation must contain exactly 16 bytes")
    value = int.from_bytes(payload, "big")
    if value & ((1 << PADDING_BITS) - 1):
        raise ValueError("the six trailing padding bits must be zero")
    return format(value >> PADDING_BITS, "0122b")


def _check_reserved(payload: int, width: int, name: str) -> None:
    if payload & ((1 << width) - 1):
        raise ValueError(f"{name} reserved bits must be zero")


def _decode_details(payload: int, hazard: Hazard) -> HazardDetails:
    values = {}
    remaining = 15
    for number in _detail_layout(hazard):
        definition = DETAIL_FIELDS[number]
        remaining -= definition.bits
        code = payload >> remaining & ((1 << definition.bits) - 1)
        value = definition.values[code]
        if value is None:
            raise ValueError(f"D{number} code {code} is reserved")
        values[number] = value
    _check_reserved(payload, remaining, "B4")
    return HazardDetails(values)


def _decode_settings(kind: int, payload: int, hazard: Hazard) -> SpecificSettings:
    if kind == SpecificSettingsType.REFINED_ELLIPSE:
        _check_reserved(payload, 3, "B1")
        return RefinedEllipse()
    if kind == SpecificSettingsType.HAZARD_CENTRE:
        _check_reserved(payload, 1, "B2")
        return HazardCentre(
            HAZARD_CENTRE_OFFSETS_DEG[payload >> 8],
            HAZARD_CENTRE_OFFSETS_DEG[payload >> 1 & 127],
        )
    if kind == SpecificSettingsType.SECONDARY_ELLIPSE:
        return SecondaryEllipse(
            float(payload >> 13),
            SECONDARY_SCALE_FACTORS[payload >> 10 & 7],
            SECONDARY_BEARINGS_DEG[payload >> 5 & 31],
            payload & 31,
        )
    return _decode_details(payload, hazard)


def decode(payload: bytes | str, reference_utc: datetime) -> CamfAlert:
    bits = to_bitstring(payload)
    reference = _utc(reference_utc, "reference_utc")
    fields = {}
    offset = 0
    for _, name, width in FIELD_LAYOUT:
        fields[name] = int(bits[offset:offset + width], 2)
        offset += width
    if fields["minute_of_week"] > 10080:
        raise ValueError("A7 time-of-week codes above 10080 are reserved")
    onset = None
    if fields["minute_of_week"]:
        onset = _week_start(reference) + timedelta(weeks=fields["week"], minutes=fields["minute_of_week"] - 1)
    hazard = Hazard(fields["hazard"])
    settings_bits = fields["specific_settings"]
    settings = _decode_settings(fields["specific_settings_type"], settings_bits, hazard)
    latitude = -90 + fields["latitude"] * LATITUDE_STEP_DEG
    longitude = -180 + fields["longitude"] * LONGITUDE_STEP_DEG
    semi_major = AXIS_LENGTHS_KM[fields["semi_major"]]
    semi_minor = AXIS_LENGTHS_KM[fields["semi_minor"]]
    if isinstance(settings, RefinedEllipse):
        latitude += (settings_bits >> 12 & 7) * LATITUDE_STEP_DEG / 8
        longitude += (settings_bits >> 9 & 7) * LONGITUDE_STEP_DEG / 8
        semi_major = REFINED_AXIS_LENGTHS_KM[fields["semi_major"]][settings_bits >> 6 & 7]
        semi_minor = REFINED_AXIS_LENGTHS_KM[fields["semi_minor"]][settings_bits >> 3 & 7]
    library_type = LibraryType(fields["library_type"])
    instruction_bits = fields["instructions"]
    instructions = (
        Instructions(instruction_bits >> 5, instruction_bits & 31)
        if library_type == LibraryType.INTERNATIONAL
        else NationalInstructions(instruction_bits)
    )
    alert = CamfAlert(
        latitude_deg=latitude,
        longitude_deg=longitude,
        semi_major_km=semi_major,
        semi_minor_km=semi_minor,
        azimuth_deg=-90 + fields["azimuth"] * AZIMUTH_STEP_DEG,
        onset_utc=onset,
        reference_utc=reference,
        message_type=MessageType(fields["message_type"]),
        country_code=fields["country_code"],
        provider_id=fields["provider_id"],
        hazard=hazard,
        severity=Severity(fields["severity"]),
        duration=Duration(fields["duration"]),
        library_type=library_type,
        library_version=fields["library_version"] + 1,
        instructions=instructions,
        specific_settings=settings,
        unused_onset_week=Week(fields["week"]) if onset is None else Week.CURRENT,
    )
    encode(alert)
    return alert


def _duration_from_minutes(duration_min: float | None) -> Duration:
    if duration_min is None:
        return Duration.UNKNOWN
    _number(duration_min, "duration_min", 0, float("inf"))
    if duration_min < 360:
        return Duration.UNDER_6_HOURS
    if duration_min < 720:
        return Duration.FROM_6_TO_12_HOURS
    if duration_min < 1440:
        return Duration.FROM_12_TO_24_HOURS
    return Duration.UNKNOWN


def _ellipse_error_bound_km(original: CamfAlert, quantised: CamfAlert) -> float:
    maximum_curvature_radius = WGS84_EQUATORIAL_RADIUS_KM / sqrt(1 - WGS84_FLATTENING * (2 - WGS84_FLATTENING))
    delta_latitude = abs(radians(original.latitude_deg - quantised.latitude_deg))
    delta_longitude = abs(radians((original.longitude_deg - quantised.longitude_deg + 180) % 360 - 180))
    centre_bound = maximum_curvature_radius * (
        delta_latitude + abs(cos(radians(quantised.latitude_deg))) * delta_longitude
    )
    axes_bound = max(
        abs(original.semi_major_km - quantised.semi_major_km),
        abs(original.semi_minor_km - quantised.semi_minor_km),
    )
    delta_azimuth = abs((original.azimuth_deg - quantised.azimuth_deg + 90) % 180 - 90)
    rotation_bound = 2 * quantised.semi_major_km * sin(radians(delta_azimuth) / 2)
    return centre_bound + axes_bound + rotation_bound


def from_track(
    lat: float,
    lon: float,
    semi_major_km: float,
    semi_minor_km: float,
    azimuth_deg: float,
    onset_utc: datetime,
    duration_min: float | None,
    reference_utc: datetime,
    hazard: Hazard = Hazard.OTHER_TEST_ALERT,
    *,
    simulation_message_type: MessageType = MessageType.TEST,
    country_code: int = UKRAINE_COUNTRY_CODE,
    severity: Severity = Severity.UNKNOWN,
    library_type: LibraryType = LibraryType.INTERNATIONAL,
    library_version: int = 1,
    instructions: Instructions | NationalInstructions = Instructions(),
    specific_settings: SpecificSettings = RefinedEllipse(),
) -> tuple[CamfAlert, float]:
    _utc(onset_utc, "onset_utc")
    alert = CamfAlert(
        latitude_deg=lat,
        longitude_deg=lon,
        semi_major_km=semi_major_km,
        semi_minor_km=semi_minor_km,
        azimuth_deg=azimuth_deg,
        onset_utc=onset_utc,
        reference_utc=reference_utc,
        duration=_duration_from_minutes(duration_min),
        message_type=simulation_message_type,
        country_code=country_code,
        provider_id=SIMULATION_PROVIDER_PLACEHOLDER,
        hazard=hazard,
        severity=severity,
        library_type=library_type,
        library_version=library_version,
        instructions=instructions,
        specific_settings=specific_settings,
    )
    quantised = decode(encode(alert), reference_utc)
    return quantised, _ellipse_error_bound_km(alert, quantised)
