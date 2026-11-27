import numpy as np
import pytest

from threatmap.learning.drift import ADWIN, DDM


def test_adwin_detects_both_directions_and_discards_old_window():
    detector = ADWIN()
    assert not any(detector.update(0.0) for _ in range(300))
    assert any([detector.update(1.0) for _ in range(150)])
    assert detector.mean > 0.9
    assert any([detector.update(0.0) for _ in range(200)])
    assert detector.mean < 0.1


def test_adwin_stable_bounded_noise_has_no_alarm_for_fixed_seed():
    rng = np.random.default_rng(43)
    assert not any(ADWIN().update(value) for value in rng.uniform(0.2, 0.4, 50))
    detector = ADWIN()
    assert not any(detector.update(value) for value in rng.uniform(0.2, 0.4, 1000))


@pytest.mark.parametrize("value", [0, 1, 0.25])
def test_ddm_constant_stream_does_not_alarm(value):
    detector = DDM()
    assert not any(detector.update(value) for _ in range(200))


def test_ddm_detects_rising_error_and_resets_next_observation():
    detector = DDM()
    for _ in range(100):
        assert not detector.update(0)
    assert detector.update(1)
    assert detector.warning
    assert not detector.update(0)
    assert detector.count == 1
    assert not detector.warning


@pytest.mark.parametrize("kind", [ADWIN, DDM])
@pytest.mark.parametrize("value", [-0.1, 1.1, float("nan"), float("inf")])
def test_invalid_stream_value_is_rejected_without_state_change(kind, value):
    detector = kind()
    with pytest.raises(ValueError):
        detector.update(value)
    assert not detector.drift
    assert len(detector.window) == 0 if kind is ADWIN else detector.count == 0
