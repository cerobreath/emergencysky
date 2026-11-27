import ast
from bisect import bisect_left
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from io import BytesIO
from math import cos, hypot, pi, radians, sin, sqrt
from pathlib import Path
import random
import tokenize

import pytest

from app.camf import (
    CamfAlert,
    Duration,
    Hazard,
    HazardCentre,
    HazardDetails,
    Instructions,
    LibraryType,
    MessageType,
    NationalInstructions,
    RefinedEllipse,
    SecondaryEllipse,
    Severity,
    Week,
    decode,
    encode,
    from_track,
    to_bitstring,
)
from app.camf.tables import (
    ASSIGNED_COUNTRY_CODES,
    AXIS_LENGTHS_KM,
    AZIMUTH_STEP_DEG,
    COUNTRY_NAMES,
    DETAIL_FIELDS,
    FIELD_LAYOUT,
    HAZARD_CENTRE_OFFSETS_DEG,
    HAZARD_DETAIL_LAYOUTS,
    HAZARD_NAMES,
    INSTRUCTIONS_A,
    INSTRUCTIONS_B,
    INSTRUCTIONS_C,
    LATITUDE_STEP_DEG,
    LONGITUDE_STEP_DEG,
    MAX_AXIS_KM,
    MIN_AXIS_KM,
    PROVIDER_NAMES,
    REFINED_AXIS_LENGTHS_KM,
    SHELTER_INSTRUCTION,
    SIMULATION_PROVIDER_PLACEHOLDER,
)


REFERENCE = datetime(2026, 11, 28, 12, tzinfo=UTC)
MONDAY = datetime(2026, 11, 23, tzinfo=UTC)
BASE = CamfAlert(
    latitude_deg=51.4982,
    longitude_deg=31.2893,
    semi_major_km=20,
    semi_minor_km=8,
    azimuth_deg=200,
    onset_utc=REFERENCE,
    reference_utc=REFERENCE,
)
OFFSETS = (
    (0, 2), (2, 11), (11, 16), (16, 23), (23, 25), (25, 26), (26, 40), (40, 42),
    (42, 43), (43, 46), (46, 56), (56, 72), (72, 89), (89, 94), (94, 99),
    (99, 105), (105, 107), (107, 122),
)


def wire_fields(alert):
    bits = to_bitstring(encode(alert))
    return [int(bits[start:end], 2) for start, end in OFFSETS]


def changed_field(payload, field_number, value):
    bits = to_bitstring(payload)
    start, end = OFFSETS[field_number - 1]
    return bits[:start] + format(value, f"0{end - start}b") + bits[end:]


def angular_difference(first, second, period=180):
    return abs((first - second + period / 2) % period - period / 2)


def test_layout_has_exactly_122_bits():
    assert sum(width for _, _, width in FIELD_LAYOUT) == 122
    assert [width for _, _, width in FIELD_LAYOUT] == [2, 9, 5, 7, 2, 1, 14, 2, 1, 3, 10, 16, 17, 5, 5, 6, 2, 15]
    payload = encode(BASE)
    assert len(payload) == 16
    assert len(to_bitstring(payload)) == 122
    assert payload[-1] & 63 == 0
    assert decode(payload, REFERENCE) == decode(to_bitstring(payload), REFERENCE)


def test_hand_constructed_vector_exercises_every_field():
    alert = replace(
        BASE,
        message_type=MessageType.ALL_CLEAR,
        country_code=502,
        provider_id=31,
        hazard=Hazard.GEO_EARTHQUAKE,
        severity=Severity.EXTREME,
        onset_utc=MONDAY + timedelta(weeks=1, days=6, hours=23, minutes=59),
        duration=Duration.FROM_12_TO_24_HOURS,
        library_type=LibraryType.COUNTRY_REGION,
        library_version=8,
        instructions=NationalInstructions(1023),
        latitude_deg=90,
        longitude_deg=180,
        semi_major_km=2500,
        semi_minor_km=MIN_AXIS_KM,
        azimuth_deg=87.1875,
        specific_settings=HazardCentre(-10, 10),
    )
    expected = (
        "11" "111110110" "11111" "0100100" "11" "1" "10011101100000" "11"
        "1" "111" "1111111111" "1111111111111111" "11111111111111111"
        "11111" "00000" "111111" "01" "000000011111110"
    )
    assert len(expected) == 122
    assert to_bitstring(encode(alert)) == expected
    assert encode(decode(expected, REFERENCE)) == encode(alert)


def test_section_331_onset_example():
    alert = replace(BASE, onset_utc=datetime(2026, 11, 30, 0, 2, tzinfo=UTC))
    assert to_bitstring(encode(alert))[25:40] == "100000000000011"
    assert decode(encode(alert), REFERENCE).onset_utc == alert.onset_utc


def test_section_352_library_example():
    assert to_bitstring(encode(replace(BASE, library_version=7)))[42:46] == "0110"


@pytest.mark.parametrize("minute", [0, 1, 2, 719, 720, 1439, 1440, 2879, 2880, 4319, 4320, 5759, 5760, 7199, 7200, 8639, 8640, 10078, 10079])
@pytest.mark.parametrize("week", [0, 1])
def test_onset_boundaries_and_annex_c_weekday_examples(minute, week):
    onset = MONDAY + timedelta(weeks=week, minutes=minute)
    fields = wire_fields(replace(BASE, onset_utc=onset))
    assert fields[5:7] == [week, minute + 1]
    assert decode(encode(replace(BASE, onset_utc=onset)), REFERENCE).onset_utc == onset


def test_reference_time_is_required_and_resolves_receiver_week():
    payload = encode(replace(BASE, onset_utc=MONDAY + timedelta(minutes=2)))
    assert decode(payload, REFERENCE).onset_utc == MONDAY + timedelta(minutes=2)
    assert decode(payload, REFERENCE + timedelta(weeks=1)).onset_utc == MONDAY + timedelta(weeks=1, minutes=2)
    with pytest.raises(TypeError):
        decode(payload)


def test_utc_week_rollover_and_subminute_flooring():
    sunday = MONDAY + timedelta(days=6, hours=23, minutes=59, seconds=59, microseconds=999999)
    monday = MONDAY + timedelta(weeks=1)
    assert wire_fields(replace(BASE, onset_utc=sunday))[5:7] == [0, 10080]
    assert wire_fields(replace(BASE, onset_utc=monday))[5:7] == [1, 1]
    after_rollover = replace(BASE, reference_utc=monday, onset_utc=monday)
    assert wire_fields(after_rollover)[5:7] == [0, 1]
    assert decode(encode(replace(BASE, onset_utc=sunday)), REFERENCE).onset_utc == sunday.replace(second=0, microsecond=0)


def test_aware_timezones_are_converted_before_week_resolution():
    offset = timezone(timedelta(hours=2))
    onset = datetime(2026, 11, 30, 1, 59, 18, tzinfo=offset)
    local_reference = REFERENCE.astimezone(offset)
    alert = replace(BASE, onset_utc=onset, reference_utc=local_reference)
    assert wire_fields(alert)[5:7] == [0, 10080]
    assert decode(encode(alert), local_reference).onset_utc == datetime(2026, 11, 29, 23, 59, tzinfo=UTC)


@pytest.mark.parametrize("week", list(Week))
def test_a7_table_not_used_value_preserves_week_bit(week):
    alert = replace(BASE, onset_utc=None, unused_onset_week=week)
    assert wire_fields(alert)[5:7] == [week, 0]
    decoded = decode(encode(alert), REFERENCE)
    assert decoded.onset_utc is None
    assert decoded.unused_onset_week == week
    assert encode(decoded) == encode(alert)


@pytest.mark.parametrize("field_name", ["onset_utc", "reference_utc"])
def test_naive_datetimes_are_rejected(field_name):
    with pytest.raises(ValueError, match="timezone-aware"):
        encode(replace(BASE, **{field_name: REFERENCE.replace(tzinfo=None)}))


@pytest.mark.parametrize("onset", [MONDAY - timedelta(microseconds=1), MONDAY + timedelta(weeks=2)])
def test_onset_outside_current_and_next_week_is_rejected(onset):
    with pytest.raises(ValueError, match="current or next"):
        encode(replace(BASE, onset_utc=onset))


@pytest.mark.parametrize(("minutes", "duration"), [
    (None, Duration.UNKNOWN), (0, Duration.UNDER_6_HOURS), (359.99, Duration.UNDER_6_HOURS),
    (360, Duration.FROM_6_TO_12_HOURS), (719.99, Duration.FROM_6_TO_12_HOURS),
    (720, Duration.FROM_12_TO_24_HOURS), (1439.99, Duration.FROM_12_TO_24_HOURS),
    (1440, Duration.UNKNOWN), (10000, Duration.UNKNOWN),
])
def test_duration_bins_follow_annex_c_8(minutes, duration):
    alert, _ = from_track(51, 31, 20, 8, 200, REFERENCE, minutes, REFERENCE)
    assert alert.duration == duration
    assert wire_fields(alert)[7] == duration


@pytest.mark.parametrize("message_type", list(MessageType))
def test_simulation_factory_has_reserved_provider_and_explicit_message_type(message_type):
    alert, error = from_track(51, 31, 20, 8, 200, REFERENCE, 20, REFERENCE, simulation_message_type=message_type)
    assert alert.message_type is message_type
    assert alert.provider_id == SIMULATION_PROVIDER_PLACEHOLDER == 0
    assert alert.is_spec_compliant_provider is False
    assert error >= 0


def test_chernihiv_example_and_shelter_instruction():
    alert, error = from_track(
        51.4982, 31.2893, 20, 8, 200, REFERENCE, 120, REFERENCE,
        hazard=Hazard.CBRNE_AIR_STRIKE, instructions=Instructions(primary=SHELTER_INSTRUCTION["primary"]),
    )
    assert alert.message_type == MessageType.TEST
    assert alert.country_code == 231
    assert alert.is_spec_compliant_provider is False
    assert alert.specific_settings_type == 0
    assert alert.azimuth_deg == 19.6875
    assert alert.semi_major_km == pytest.approx(19.992361181584055)
    assert abs(alert.latitude_deg - 51.4982) <= 180 / 65535 / 16
    assert abs(alert.longitude_deg - 31.2893) <= 360 / 131071 / 16
    assert 0 < error < 0.35
    assert alert.instructions.primary_text == "Seek shelter in a building immediately. Stay under cover and stay informed."
    assert alert.instructions.secondary_text is None
    assert encode(decode(encode(alert), REFERENCE)) == encode(alert)


@pytest.mark.parametrize("angle", [-1080, -270, -180, -90, -89, 0, 20, 87.1875, 89.9, 90, 180, 200, 360, 1000])
def test_azimuth_is_cyclic_and_uses_east_towards_north(angle):
    decoded = decode(encode(replace(BASE, azimuth_deg=angle)), REFERENCE)
    assert -90 <= decoded.azimuth_deg <= 87.1875
    assert angular_difference(angle, decoded.azimuth_deg) <= 1.40625 + 1e-12
    assert wire_fields(replace(BASE, azimuth_deg=0))[15] == 32
    assert wire_fields(replace(BASE, azimuth_deg=90))[15] == 0


@pytest.mark.parametrize("coordinate,values,field_number", [
    ("latitude_deg", [-90, 90], 12), ("longitude_deg", [-180, 180], 13),
])
@pytest.mark.parametrize("settings", [RefinedEllipse(), HazardCentre(-10, 10)])
def test_coordinate_endpoints(coordinate, values, field_number, settings):
    for value in values:
        alert = replace(BASE, **{coordinate: value}, specific_settings=settings)
        decoded = decode(encode(alert), REFERENCE)
        assert getattr(decoded, coordinate) == value
        expected = 0 if value < 0 else (65535 if field_number == 12 else 131071)
        assert wire_fields(alert)[field_number - 1] == expected


def test_logarithmic_axes_reproduce_annex_c_14_and_15():
    rounded = (
        0.216, 0.292, 0.395, 0.535, 0.723, 0.978, 1.322, 1.788,
        2.418, 3.269, 4.421, 5.979, 8.085, 10.933, 14.784, 19.992,
        27.035, 36.559, 49.439, 66.855, 90.407, 122.255, 165.324, 223.564,
        302.322, 408.824, 552.846, 747.603, 1010.970, 1367.116, 1848.727, 2500.000,
    )
    assert tuple(round(length, 3) for length in AXIS_LENGTHS_KM) == rounded
    assert MIN_AXIS_KM == pytest.approx(6378.137 * pi / 65535 / sqrt(2), abs=1e-15)


@pytest.mark.parametrize("code", range(32))
@pytest.mark.parametrize("refinement", range(8))
def test_every_refined_axis_value_reencodes_exactly(code, refinement):
    length = AXIS_LENGTHS_KM[code]
    delta = length - (AXIS_LENGTHS_KM[code - 1] if code else 0)
    refined = length - refinement * delta / 8
    alert = replace(BASE, semi_major_km=refined, semi_minor_km=refined)
    fields = wire_fields(alert)
    assert fields[13:15] == [code, code]
    assert fields[17] >> 6 & 7 == refinement
    assert fields[17] >> 3 & 7 == refinement
    assert decode(encode(alert), REFERENCE).semi_major_km == refined


def test_refined_coordinates_are_added_and_refined_axes_are_subtracted():
    alert = replace(
        BASE,
        latitude_deg=-90 + (40000 + 7 / 8) * 180 / 65535,
        longitude_deg=-180 + (50000 + 6 / 8) * 360 / 131071,
        semi_major_km=REFINED_AXIS_LENGTHS_KM[15][5],
        semi_minor_km=REFINED_AXIS_LENGTHS_KM[12][4],
    )
    fields = wire_fields(alert)
    assert fields[11:15] == [40000, 50000, 15, 12]
    assert fields[16:] == [0, int("111110101100000", 2)]
    decoded = decode(encode(alert), REFERENCE)
    assert decoded.latitude_deg == pytest.approx(alert.latitude_deg)
    assert decoded.longitude_deg == pytest.approx(alert.longitude_deg)


@pytest.mark.parametrize("code", range(128))
def test_every_b2_offset_including_zero_gap(code):
    expected = -10 + (code if code < 64 else code + 1) * 0.15625
    alert = replace(BASE, specific_settings=HazardCentre(expected, expected))
    assert wire_fields(alert)[16:] == [1, code << 8 | code << 1]
    assert decode(encode(alert), REFERENCE).specific_settings == HazardCentre(expected, expected)
    assert 0 not in HAZARD_CENTRE_OFFSETS_DEG


def test_b2_zero_offset_quantisation_does_not_invent_zero_code():
    decoded = decode(encode(replace(BASE, specific_settings=HazardCentre(0, 0))), REFERENCE)
    assert decoded.specific_settings == HazardCentre(-0.15625, -0.15625)


@pytest.mark.parametrize("shift", range(4))
@pytest.mark.parametrize("scale_code", range(8))
@pytest.mark.parametrize("bearing_code", range(32))
def test_every_b3_geometry_code(shift, scale_code, bearing_code):
    settings = SecondaryEllipse(shift, (scale_code + 1) * 0.25, bearing_code * 11.25, 1)
    alert = replace(BASE, specific_settings=settings)
    assert wire_fields(alert)[16:] == [2, shift << 13 | scale_code << 10 | bearing_code << 5 | 1]
    assert decode(encode(alert), REFERENCE).specific_settings == settings


def test_secondary_ellipse_evacuation_requires_ic_a_03():
    settings = SecondaryEllipse(2, 0.25, 90, 0)
    with pytest.raises(ValueError, match="IC-A-03"):
        encode(replace(BASE, specific_settings=settings))
    alert = replace(BASE, specific_settings=settings, instructions=Instructions(primary=2))
    assert decode(encode(alert), REFERENCE).specific_settings == settings


def test_secondary_ellipse_figure_8_vector():
    settings = SecondaryEllipse(2, 1, 180, 1)
    assert wire_fields(replace(BASE, specific_settings=settings))[17] == int("100111000000001", 2)


def test_complete_reference_tables_and_assignments():
    assert len(COUNTRY_NAMES) == 512
    assert len(ASSIGNED_COUNTRY_CODES) == 252
    assert COUNTRY_NAMES[231] == "Ukraine"
    assert COUNTRY_NAMES[248] == "Zambia"
    assert COUNTRY_NAMES[249] == COUNTRY_NAMES[499] == COUNTRY_NAMES[511] == "Reserved"
    assert [COUNTRY_NAMES[code] for code in (500, 501, 502)] == ["EU Organisations", "UN Organisations", "International"]
    assert PROVIDER_NAMES == ("Reserved",) * 32
    assert len(Hazard) == 114
    assert HAZARD_NAMES[113] == "OTHER - Test alert"
    assert HAZARD_NAMES[114:] == ("reserved",) * 14
    assert set(DETAIL_FIELDS) == set(range(1, 37))
    assert set(number for layout in HAZARD_DETAIL_LAYOUTS.values() for number in layout) == set(DETAIL_FIELDS)
    for definition in DETAIL_FIELDS.values():
        assert len(definition.values) == 1 << definition.bits
        assert definition.section.startswith("Annex C.18.4.35.")


@pytest.mark.parametrize("country", sorted(ASSIGNED_COUNTRY_CODES))
def test_every_assigned_country_code(country):
    alert = replace(BASE, country_code=country)
    assert wire_fields(alert)[1] == country
    assert decode(encode(alert), REFERENCE).country_code == country


@pytest.mark.parametrize("hazard", list(Hazard))
def test_every_assigned_hazard_code(hazard):
    alert = replace(BASE, hazard=hazard)
    assert wire_fields(alert)[3] == hazard
    assert decode(encode(alert), REFERENCE).hazard is hazard


@pytest.mark.parametrize("hazard", list(HAZARD_DETAIL_LAYOUTS))
def test_every_b4_assigned_code_and_reserved_code(hazard):
    layout = HAZARD_DETAIL_LAYOUTS[hazard]
    baseline = {number: 0 for number in layout}
    for tested_number in layout:
        for code, value in enumerate(DETAIL_FIELDS[tested_number].values):
            codes = baseline | {tested_number: code}
            used = 0
            expected = 0
            for number in layout:
                width = DETAIL_FIELDS[number].bits
                expected = expected << width | codes[number]
                used += width
            expected <<= 15 - used
            payload = encode(replace(BASE, hazard=hazard, specific_settings=HazardDetails.from_codes(baseline)))
            if value is None:
                with pytest.raises(ValueError, match="reserved"):
                    HazardDetails.from_codes(codes)
                with pytest.raises(ValueError, match="reserved"):
                    decode(changed_field(payload, 18, expected), REFERENCE)
            else:
                settings = HazardDetails.from_codes(codes)
                alert = replace(BASE, hazard=hazard, specific_settings=settings)
                assert wire_fields(alert)[16:] == [3, expected]
                assert decode(encode(alert), REFERENCE).specific_settings == settings


def test_b4_does_not_guess_overlapping_bins_or_undefined_layouts():
    assert DETAIL_FIELDS[26].values[17:21] == ("> 1000", "> 2000", "> 3000", "> 5000")
    with pytest.raises(ValueError, match="assigned value"):
        encode(replace(BASE, hazard=Hazard.MET_COLD_WAVE, specific_settings=HazardDetails({6: -24})))
    with pytest.raises(ValueError, match="no B4 layout"):
        encode(replace(BASE, specific_settings=HazardDetails({})))
    with pytest.raises(ValueError, match="exactly D fields"):
        encode(replace(BASE, hazard=Hazard.GEO_EARTHQUAKE, specific_settings=HazardDetails({1: "1.0-1.9 Micro"})))


@pytest.mark.parametrize("primary", range(32))
def test_all_primary_instructions(primary):
    alert = replace(BASE, instructions=Instructions(primary=primary))
    assert wire_fields(alert)[10] == primary << 5
    assert decode(encode(alert), REFERENCE).instructions.primary == primary


@pytest.mark.parametrize("secondary", range(32))
def test_all_secondary_instructions_and_reserved_values(secondary):
    alert = replace(BASE, instructions=Instructions(secondary=secondary))
    if secondary and INSTRUCTIONS_B[secondary] == "reserved":
        with pytest.raises(ValueError, match="reserved"):
            encode(alert)
    else:
        assert wire_fields(alert)[10] == secondary
        assert decode(encode(alert), REFERENCE).instructions.secondary == secondary


@pytest.mark.parametrize("instruction", range(32))
def test_all_secondary_ellipse_instructions(instruction):
    alert = replace(BASE, instructions=Instructions(primary=2), specific_settings=SecondaryEllipse(0, 1, 0, instruction))
    if instruction and INSTRUCTIONS_C[instruction] == "reserved":
        with pytest.raises(ValueError, match="reserved"):
            encode(alert)
    else:
        assert decode(encode(alert), REFERENCE).specific_settings.instruction == instruction


@pytest.mark.parametrize("version", range(1, 9))
def test_human_library_version_is_one_based(version):
    alert = replace(BASE, library_version=version)
    assert wire_fields(alert)[9] == version - 1
    assert decode(encode(alert), REFERENCE).library_version == version


def test_national_instruction_bits_stay_opaque():
    for value in range(1024):
        alert = replace(BASE, library_type=LibraryType.COUNTRY_REGION, instructions=NationalInstructions(value))
        decoded = decode(encode(alert), REFERENCE)
        assert decoded.instructions == NationalInstructions(value)
        assert wire_fields(alert)[10] == value
    with pytest.raises(ValueError, match="NationalInstructions"):
        encode(replace(BASE, library_type=LibraryType.COUNTRY_REGION))
    with pytest.raises(ValueError, match="requires Instructions"):
        encode(replace(BASE, instructions=NationalInstructions(0)))


def test_random_valid_alerts_round_trip_and_obey_quantisation_bounds():
    generator = random.Random(20261128)
    refined_axis_choices = sorted(value for row in REFINED_AXIS_LENGTHS_KM for value in row)
    for _ in range(500):
        kind = generator.randrange(4)
        hazard = generator.choice(list(HAZARD_DETAIL_LAYOUTS) if kind == 3 else list(Hazard))
        settings = (
            RefinedEllipse(),
            HazardCentre(generator.uniform(-10, 10), generator.uniform(-10, 10)),
            SecondaryEllipse(generator.uniform(0, 3), generator.uniform(0.25, 2), generator.uniform(-720, 720), 1),
            HazardDetails.from_codes({
                number: generator.choice([code for code, value in enumerate(DETAIL_FIELDS[number].values) if value is not None])
                for number in HAZARD_DETAIL_LAYOUTS.get(hazard, ())
            }),
        )[kind]
        minimum = MIN_AXIS_KM / 8 if kind == 0 else MIN_AXIS_KM
        semi_major = generator.uniform(minimum, 2500)
        semi_minor = generator.uniform(minimum, semi_major)
        alert = replace(
            BASE,
            latitude_deg=generator.uniform(-90, 90), longitude_deg=generator.uniform(-180, 180),
            semi_major_km=semi_major, semi_minor_km=semi_minor, azimuth_deg=generator.uniform(-1000, 1000),
            message_type=generator.choice(list(MessageType)), country_code=generator.choice(sorted(ASSIGNED_COUNTRY_CODES)),
            provider_id=generator.randrange(32), hazard=hazard, severity=generator.choice(list(Severity)),
            onset_utc=MONDAY + timedelta(minutes=generator.randrange(20160)), duration=generator.choice(list(Duration)),
            library_version=generator.randrange(1, 9), instructions=Instructions(generator.randrange(32), generator.randrange(29)),
            specific_settings=settings,
        )
        payload = encode(alert)
        decoded = decode(payload, REFERENCE)
        assert encode(decoded) == payload
        assert decoded.onset_utc == alert.onset_utc
        assert decoded.hazard == hazard
        assert decoded.message_type == alert.message_type
        assert decoded.instructions == alert.instructions
        divisions = 8 if kind == 0 else 1
        assert abs(alert.latitude_deg - decoded.latitude_deg) <= LATITUDE_STEP_DEG / divisions / 2 + 1e-12
        assert abs(alert.longitude_deg - decoded.longitude_deg) <= LONGITUDE_STEP_DEG / divisions / 2 + 1e-12
        assert angular_difference(alert.azimuth_deg, decoded.azimuth_deg) <= AZIMUTH_STEP_DEG / 2 + 1e-12
        choices = refined_axis_choices if kind == 0 else AXIS_LENGTHS_KM
        for original, quantised in ((semi_major, decoded.semi_major_km), (semi_minor, decoded.semi_minor_km)):
            index = bisect_left(choices, original)
            neighbours = choices[max(0, index - 1):min(len(choices), index + 1)]
            assert abs(original - quantised) <= min(abs(original - value) for value in neighbours) + 1e-10


def test_factory_error_bounds_pointwise_planar_ellipse_displacements():
    generator = random.Random(122)
    for settings in (RefinedEllipse(), HazardCentre(0.15625, -0.15625)):
        for _ in range(80):
            latitude = generator.uniform(-89, 89)
            longitude = generator.uniform(-179, 179)
            major = generator.uniform(1, 2500)
            minor = generator.uniform(MIN_AXIS_KM, major)
            angle = generator.uniform(-540, 540)
            quantised, error = from_track(latitude, longitude, major, minor, angle, REFERENCE, 30, REFERENCE, specific_settings=settings)
            centre_x = radians(quantised.longitude_deg - longitude) * 6378.137 * cos(radians(latitude))
            centre_y = radians(quantised.latitude_deg - latitude) * 6378.137
            original_angle = radians(angle % 180)
            new_angle = original_angle + radians((quantised.azimuth_deg - angle + 90) % 180 - 90)
            for index in range(32):
                parameter = index * 2 * pi / 32
                original_x = major * cos(parameter) * cos(original_angle) - minor * sin(parameter) * sin(original_angle)
                original_y = major * cos(parameter) * sin(original_angle) + minor * sin(parameter) * cos(original_angle)
                quantised_x = centre_x + quantised.semi_major_km * cos(parameter) * cos(new_angle) - quantised.semi_minor_km * sin(parameter) * sin(new_angle)
                quantised_y = centre_y + quantised.semi_major_km * cos(parameter) * sin(new_angle) + quantised.semi_minor_km * sin(parameter) * cos(new_angle)
                assert hypot(quantised_x - original_x, quantised_y - original_y) <= error + 1e-6


@pytest.mark.parametrize(("name", "value"), [
    ("latitude_deg", -90.1), ("latitude_deg", 90.1), ("longitude_deg", -180.1), ("longitude_deg", 180.1),
    ("semi_major_km", 2500.1), ("semi_minor_km", 0), ("semi_major_km", 7),
    ("message_type", 4), ("message_type", -1), ("country_code", 249), ("country_code", 499),
    ("country_code", 503), ("provider_id", -1), ("provider_id", 32), ("hazard", 114),
    ("severity", 4), ("duration", 4), ("library_type", 2), ("library_version", 0), ("library_version", 9),
    ("provider_id", 0.5), ("country_code", True), ("severity", False),
])
def test_invalid_fields_are_rejected(name, value):
    with pytest.raises(ValueError):
        encode(replace(BASE, **{name: value}))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), True, "0"])
@pytest.mark.parametrize("name", ["latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "azimuth_deg"])
def test_nonfinite_and_nonnumeric_geometry_is_rejected(name, value):
    with pytest.raises(ValueError):
        encode(replace(BASE, **{name: value}))


@pytest.mark.parametrize("duration", [-1, float("nan"), float("inf"), True])
def test_invalid_factory_durations(duration):
    with pytest.raises(ValueError):
        from_track(51, 31, 20, 8, 200, REFERENCE, duration, REFERENCE)


@pytest.mark.parametrize("payload", [b"", bytes(15), bytes(17), "0" * 121, "0" * 123, "0" * 121 + "x", "0" * 122 + "000000"])
def test_malformed_payloads(payload):
    with pytest.raises(ValueError):
        decode(payload, REFERENCE)


def test_nonzero_padding_is_rejected():
    payload = encode(BASE)
    with pytest.raises(ValueError, match="padding"):
        decode(payload[:-1] + bytes([payload[-1] | 1]), REFERENCE)


@pytest.mark.parametrize(("number", "value"), [(2, 249), (2, 511), (4, 114), (4, 127), (7, 10081), (7, 16383)])
def test_reserved_top_level_values_are_rejected(number, value):
    with pytest.raises(ValueError):
        decode(changed_field(encode(BASE), number, value), REFERENCE)


@pytest.mark.parametrize("settings", [RefinedEllipse(), HazardCentre(-10, 10), HazardDetails.from_codes({6: 0})])
def test_nonzero_reserved_specific_setting_bits_are_rejected(settings):
    alert = replace(BASE, hazard=Hazard.MET_COLD_WAVE, specific_settings=settings)
    fields = wire_fields(alert)
    with pytest.raises(ValueError, match="reserved"):
        decode(changed_field(encode(alert), 18, fields[17] | 1), REFERENCE)


@pytest.mark.parametrize(("coordinate", "refinement"), [(12, 1 << 12), (13, 1 << 9)])
def test_refinements_cannot_push_coordinates_past_geodetic_endpoints(coordinate, refinement):
    alert = replace(BASE, latitude_deg=90, longitude_deg=180)
    fields = wire_fields(alert)
    with pytest.raises(ValueError):
        decode(changed_field(encode(alert), 18, fields[17] | refinement), REFERENCE)


def test_source_files_have_no_comments_or_docstrings():
    for path in Path(__file__).resolve().parents[1].rglob("*.py"):
        if any(part.startswith(".") for part in path.relative_to(Path(__file__).resolve().parents[1]).parts):
            continue
        source = path.read_bytes()
        assert not [token for token in tokenize.tokenize(BytesIO(source).readline) if token.type == tokenize.COMMENT], path
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node) is None, path
