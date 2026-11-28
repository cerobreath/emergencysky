from threatmap.taxonomy import default_taxonomy
from threatmap.tracker import Tracker


def test_type_max_speed_comes_from_the_taxonomy_upper_figure():
    tax = default_taxonomy()
    assert tax.max_speed_kmh("shahed") == 200
    assert tax.max_speed_kmh("jet_shahed") == 600
    assert tax.max_speed_kmh("banderol") == 700
    assert tax.max_speed_kmh("uav_unknown") == 600
    assert tax.max_speed_kmh("unknown") is None


def test_track_speed_cap_is_the_most_permissive_candidate_and_needs_every_limit(track):
    tracker = Tracker()
    track.type_candidates = ["shahed"]
    assert tracker._speed_cap(track) == 200
    track.type_candidates = ["shahed", "jet_shahed"]
    assert tracker._speed_cap(track) == 600
    track.type_candidates = ["shahed", "unknown"]
    assert tracker._speed_cap(track) is None
