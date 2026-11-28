import io
from datetime import UTC, datetime

from PIL import Image

from threatmap import galileo_card as card
from threatmap.geo import haversine_km
from threatmap.warning import camf, warning_event


def _decoded(event):
    frame = bytes.fromhex(event["data"]["camf"]["camf_hex"])
    return camf.decode(frame, reference_utc=datetime.fromisoformat(event["time"])), camf.to_bitstring(frame)


def test_field_slices_follow_the_camf_layout(track):
    alert, bits = _decoded(warning_event(track))
    slices = card.field_slices(bits)
    assert [code for code, *_ in slices] == [code for code, _, _ in camf.tables.FIELD_LAYOUT]
    assert "".join(value for *_, value in slices) == bits
    assert sum(len(value) for *_, value in slices) == 122
    assert set(card.FIELD_NAMES_UK) == {code for code, *_ in slices}


def test_every_field_has_a_ukrainian_meaning(track):
    alert, bits = _decoded(warning_event(track))
    meanings = {code: card.field_meaning(code, value, alert) for code, _, _, value in card.field_slices(bits)}
    assert meanings["A1"] == "Тривога"
    assert meanings["A2"] == "Україна"
    assert meanings["A4"] == "Повітряний удар"
    assert meanings["A5"] == "Сувора"
    assert meanings["A8"] == "до 6 год"
    assert meanings["A11"].startswith("A3 В укриття")
    assert "UTC+2" in meanings["A7"]


def test_decoded_centre_matches_the_warning_ellipse(track):
    event = warning_event(track)
    ellipse = event["data"]["cap"]["info"][0]["area"][0]["ellipse"]
    alert, _ = _decoded(event)
    error = haversine_km((ellipse["latitude_deg"], ellipse["longitude_deg"]), (alert.latitude_deg, alert.longitude_deg))
    assert error <= 0.05
    assert error <= event["data"]["camf"]["quantisation_error_km"]


def test_compass_bearing_converts_camf_azimuth():
    alert = camf.decode(camf.encode(camf.CamfAlert(
        latitude_deg=51.5, longitude_deg=31.3, semi_major_km=20, semi_minor_km=8, azimuth_deg=0,
        onset_utc=datetime(2026, 11, 28, 12, tzinfo=UTC), reference_utc=datetime(2026, 11, 28, 12, tzinfo=UTC),
    )), reference_utc=datetime(2026, 11, 28, 12, tzinfo=UTC))
    assert card.compass_bearing(alert) == 90.0


def test_summary_is_plain_ukrainian(track):
    alert, bits = _decoded(warning_event(track))
    lines = card.summary(alert)
    assert lines[0] == "Загроза: повітряний удар · Сувора · Тривога"
    assert "км" in lines[1] and "н. п." in lines[1]
    assert lines[2].startswith("З сб 14:")
    assert lines[3].startswith("Дія: В укриття")
    text = card.text_reply(alert, bits)
    assert text.startswith(card.SIMULATION_LABEL) and bits in text and "{" not in text


def test_card_renders_a_png(track):
    alert, bits = _decoded(warning_event(track))
    image = Image.open(io.BytesIO(card.render_card(alert, bits)))
    assert image.format == "PNG" and image.width == card.W and 1000 < image.height < 1500
    assert card.SIMULATION_LABEL in card.caption(alert) and len(card.caption(alert)) <= 1024
