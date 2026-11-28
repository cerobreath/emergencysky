from threatmap.gazetteer import default_gazetteer
from threatmap.models import MessageKind, ParseResult, PlaceRef, PlaceRole, RawMessage, TargetObs, Valued
from threatmap.motion import warning_view
from threatmap.taxonomy import default_taxonomy
from threatmap.tracker import Track, Tracker, TrackPoint
from threatmap.warning import warning_ellipse

KHALYAVYN = (51.589, 31.293)


def _summary_obs():
    places = [PlaceRef(raw=n, name=n, role=PlaceRole.AT, lat=lat, lon=lon) for n, lat, lon in (
        ("Чернігів", 51.494, 31.294), ("Ніжин", 51.046, 31.881), ("Мена", 51.52, 32.21))]
    return TargetObs(type_candidates=["uav_unknown"], places=places)


def test_a_list_of_far_apart_places_is_not_a_position():
    tracker = Tracker()
    msg = RawMessage(source="alpha", msg_id=1, ts=1000, text="дрони біля Чернігова, Ніжина, Мени")
    touched = tracker.update(ParseResult(msg=msg, kind=MessageKind.TRACK_UPDATE, targets=[_summary_obs()]))
    assert all(t.last is None for t in touched)


def test_stated_destination_gives_the_warning_zone_a_course():
    t = Track(id=1, created_ts=0, updated_ts=0, type_candidates=["shahed"], stated_to=["Чернігів"])
    t.points.append(TrackPoint(0, *KHALYAVYN, "Халявин", PlaceRole.VIA, "bravo", "bravo:1"))
    view = warning_view(t, default_taxonomy(), default_gazetteer())
    assert view is not t and t.heading.value is None
    assert view.heading.source == "stated" and 160 <= view.heading.value <= 200
    assert view.speed.source == "prior" and view.speed.value > 0
    assert warning_ellipse(view)["latitude_deg"] < KHALYAVYN[0]


def test_computed_course_wins_over_the_stated_one():
    t = Track(id=1, created_ts=0, updated_ts=0, type_candidates=["shahed"], stated_to=["Чернігів"],
              speed=Valued(180.0, "computed"), heading=Valued(0.0, "computed"))
    t.points.append(TrackPoint(0, *KHALYAVYN, "Халявин", PlaceRole.AT, "bravo", "bravo:1"))
    assert warning_view(t, default_taxonomy(), default_gazetteer()) is t
