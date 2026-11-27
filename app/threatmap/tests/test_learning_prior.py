import numpy as np
import pytest

from threatmap.learning.prior import BayesianChangepoint, OnlineDirichlet


def test_dirichlet_daily_decay_floor_and_normalization():
    prior = OnlineDirichlet([2, 3], half_life_days=1, alpha=[10, 4])
    np.testing.assert_allclose(prior.update([0, 2]), [5 / 9, 4 / 9])
    np.testing.assert_allclose(prior.alpha, [5, 4])
    for _ in range(20):
        prior.update([0, 0])
    np.testing.assert_allclose(prior.alpha, [2, 3])
    np.testing.assert_allclose(prior.probabilities, [0.4, 0.6])


def test_dirichlet_half_life_is_in_days():
    prior = OnlineDirichlet([0.1, 0.1], half_life_days=180, alpha=[100, 200])
    for _ in range(180):
        prior.update([0, 0])
    np.testing.assert_allclose(prior.alpha, [50, 100])


def test_bocpd_normalized_original_constant_hazard_and_detects_mix_shift():
    detector = BayesianChangepoint([0.5, 0.5])
    stationary = [detector.update([10, 0]) for _ in range(90)]
    assert not any(stationary[7:])
    alarms = []
    for _ in range(10):
        alarms.append(detector.update([0, 10]))
        assert detector.run_probabilities.sum() == pytest.approx(1)
        assert detector.run_probabilities[0] == pytest.approx(1 / 90)
    assert any(alarms[:3])


def test_bocpd_uses_calendar_zero_days_and_ignores_startup_alarm():
    detector = BayesianChangepoint([1, 1])
    for _ in range(120):
        assert not detector.update([0, 0])
    assert detector.short_run_probability == pytest.approx(1 - (89 / 90) ** 7)
    assert len(detector.run_probabilities) == 121


def test_bocpd_reset_stats_exclude_the_previous_segment():
    detector = BayesianChangepoint([1, 2])
    detector.update([3, 0])
    np.testing.assert_allclose(detector.parameters, [[1, 2], [4, 2]])
    detector.update([0, 2])
    np.testing.assert_allclose(detector.parameters, [[1, 2], [1, 4], [4, 4]])


@pytest.mark.parametrize("counts", [[-1, 0], [float("nan"), 1], [1], [0.5, 1]])
def test_bocpd_rejects_invalid_counts(counts):
    with pytest.raises(ValueError):
        BayesianChangepoint([1, 1]).update(counts)
