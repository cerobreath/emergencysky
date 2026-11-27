import numpy as np
import pytest

from threatmap.learning.labels import ABSTAIN, LabelVote, dawid_skene, source_dependence


def test_recovers_binary_source_reliability_with_abstention():
    rng = np.random.default_rng(31)
    truth = rng.binomial(1, 0.35, 5000)
    sensitivity = np.array([0.91, 0.83, 0.76, 0.88])
    specificity = np.array([0.94, 0.87, 0.81, 0.89])
    probability = np.where(truth[:, None] == 1, sensitivity, 1 - specificity)
    observations = (rng.random(probability.shape) < probability).astype(int)
    observations[rng.random(probability.shape) < 0.15] = ABSTAIN
    fitted = dawid_skene(observations)
    assert fitted["converged"]
    np.testing.assert_allclose(fitted["sensitivity"], sensitivity, atol=0.045)
    np.testing.assert_allclose(fitted["specificity"], specificity, atol=0.045)
    assert abs(fitted["prevalence"] - truth.mean()) < 0.025
    assert ((fitted["posterior"] >= 0.5) == truth).mean() > 0.9


def test_abstaining_source_keeps_prior_and_does_not_become_negative():
    labels = np.array([[1, 1], [0, 0], [1, 0], [ABSTAIN, ABSTAIN]])
    baseline = dawid_skene(labels)
    padded = dawid_skene(np.c_[labels, np.full(len(labels), ABSTAIN)])
    np.testing.assert_allclose(baseline["posterior"], padded["posterior"])
    assert padded["sensitivity"][-1] == pytest.approx(2 / 3)
    assert padded["specificity"][-1] == pytest.approx(2 / 3)
    assert padded["posterior"][-1] == pytest.approx(padded["prevalence"])


def test_copy_detection_is_directional_and_strictly_above_eighty_percent():
    votes = []
    for index in range(10):
        item = (f"2025-01-{index + 1:02}", "city")
        votes.extend([LabelVote("original", item, index * 1000),
                      LabelVote("copy", item, index * 1000 + (90 if index < 9 else 121)),
                      LabelVote("boundary", item, index * 1000 + (100 if index < 8 else 250))])
    dependence = source_dependence(votes)
    assert dependence["copy"]["weight"] == 0.25
    assert dependence["copy"]["copied_from"][0]["fraction"] == pytest.approx(0.9)
    assert dependence["original"]["weight"] == 1
    assert dependence["boundary"]["weight"] == 1


def test_copy_detection_requires_same_item_and_label_and_breaks_ties_once():
    votes = [LabelVote("a", ("2025-01-01", "city"), 100),
             LabelVote("b", ("2025-01-01", "city"), 100),
             LabelVote("c", ("2025-01-01", "other"), 110),
             LabelVote("d", ("2025-01-01", "city"), 110, 0)]
    result = source_dependence(votes)
    assert result["a"]["weight"] == 1
    assert result["b"]["weight"] == 0.25
    assert result["c"]["weight"] == result["d"]["weight"] == 1


def test_downweighting_a_copy_reduces_its_evidence():
    labels = np.array([[1, 1, 0]] * 20 + [[0, 0, 0]] * 50 + [[1, 1, 1]] * 50)
    full = dawid_skene(labels)
    weighted = dawid_skene(labels, [1, 0.25, 1])
    assert weighted["posterior"][0] < full["posterior"][0]


@pytest.mark.parametrize("labels", [[], [[2]], [[float("nan")]], [[0.5]]])
def test_invalid_label_matrix_is_rejected(labels):
    with pytest.raises(ValueError):
        dawid_skene(labels)
