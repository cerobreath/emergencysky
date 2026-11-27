import json
from dataclasses import replace

import numpy as np
import pytest

from threatmap.learning.promotion import DailyScore, append_decision, evaluate_promotion, paired_bootstrap


def scores(days=30, events=1):
    baseline = [DailyScore(f"2025-01-{day + 1:02}", 0.3, 0.6, 0.4, {"low": 0.5, "high": 0.3}, events,
                           f"same-labels-{day}") for day in range(days)]
    candidate = [replace(row, brier=0.2, log_loss=0.4, expected_cost=0.2,
                         tier_costs={"low": 0.3, "high": 0.1}) for row in baseline]
    return baseline, candidate


def test_promotes_only_when_every_gate_passes_and_bootstrap_is_reproducible():
    baseline, candidate = scores()
    first = evaluate_promotion(baseline, candidate, 0.9)
    second = evaluate_promotion(baseline, candidate, 0.9)
    assert first == second
    assert first.promote
    assert not first.reasons
    assert first.resamples == 2000
    assert first.improvements["expected_cost"]["lower_95"] > 0


def test_bootstrap_pairs_whole_days_and_not_individual_labels():
    means, lower, upper = paired_bootstrap([[1, 2], [-1, -2], [3, 6]])
    assert means[1] == pytest.approx(2 * means[0])
    assert lower[1] == pytest.approx(2 * lower[0])
    assert upper[1] == pytest.approx(2 * upper[0])
    assert lower[0] < means[0] < upper[0]


@pytest.mark.parametrize("coverage", [0.87, 0.93])
def test_coverage_band_includes_boundaries(coverage):
    assert evaluate_promotion(*scores(), coverage).promote


@pytest.mark.parametrize("coverage,reason", [(None, "coverage_unavailable_on_paired_labels"),
                                            (0.86, "coverage_outside_target_band"),
                                            (0.94, "coverage_outside_target_band")])
def test_missing_or_bad_coverage_blocks_promotion(coverage, reason):
    decision = evaluate_promotion(*scores(), coverage)
    assert not decision.promote
    assert reason in decision.reasons


def test_active_drift_blocks_improving_candidate():
    decision = evaluate_promotion(*scores(), 0.9, active_drift=True)
    assert not decision.promote
    assert "active_drift_alarm" in decision.reasons


def test_one_worse_tier_blocks_even_if_overall_cost_improves():
    baseline, candidate = scores()
    candidate = [replace(row, tier_costs={"low": 0.1, "high": 0.4}) for row in candidate]
    decision = evaluate_promotion(baseline, candidate, 0.9)
    assert not decision.promote
    assert "worse_tier:high" in decision.reasons


def test_minimum_history_uses_days_or_events():
    assert not evaluate_promotion(*scores(29, 1), 0.9).promote
    assert evaluate_promotion(*scores(1, 100), 0.9).promote


def test_equal_models_cannot_promote():
    baseline, _ = scores()
    decision = evaluate_promotion(baseline, baseline, 0.9)
    assert not decision.promote
    assert len([r for r in decision.reasons if r.startswith("no_significant")]) == 3


def test_changed_labels_dates_or_duplicate_days_block_promotion():
    baseline, candidate = scores()
    changed = [replace(candidate[0], label_key="different"), *candidate[1:]]
    assert "different_delayed_labels" in evaluate_promotion(baseline, changed, 0.9).reasons
    assert "different_label_days" in evaluate_promotion(baseline, candidate[1:], 0.9).reasons
    assert "duplicate_days" in evaluate_promotion(baseline, candidate + [candidate[0]], 0.9).reasons


def test_log_appends_every_decision_including_rejections(tmp_path):
    path = tmp_path / "model-changes.jsonl"
    allowed = evaluate_promotion(*scores(), 0.9)
    rejected = evaluate_promotion(*scores(), None)
    append_decision(path, allowed, {"dry_run": True})
    append_decision(path, rejected, {"dry_run": True})
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [record["decision"]["promote"] for record in records] == [True, False]
    assert all(record["context"]["dry_run"] for record in records)


def test_nonfinite_scores_and_missing_tiers_are_rejected():
    with pytest.raises(ValueError):
        DailyScore("day", np.nan, 0.2, 0.3, {"low": 0.1}, 1, "labels")
    baseline, candidate = scores()
    candidate[0] = replace(candidate[0], tier_costs={"low": 0.1})
    assert "different_cost_tiers" in evaluate_promotion(baseline, candidate, 0.9).reasons
