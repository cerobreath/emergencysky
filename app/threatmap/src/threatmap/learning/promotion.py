import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class DailyScore:
    day: str
    brier: float
    log_loss: float
    expected_cost: float
    tier_costs: dict[str, float]
    labelled_events: int
    label_key: str

    def __post_init__(self):
        values = [self.brier, self.log_loss, self.expected_cost, *self.tier_costs.values()]
        if not values or not all(isfinite(v) and v >= 0 for v in values):
            raise ValueError("daily losses must be finite and nonnegative")
        if not self.day or not self.label_key or self.labelled_events < 0 or not self.tier_costs:
            raise ValueError("daily scores need a day, shared label key, tiers and an event count")


@dataclass(frozen=True)
class PromotionDecision:
    champion: str
    challenger: str
    promote: bool
    reasons: tuple[str, ...]
    days: int
    labelled_events: int
    improvements: dict[str, dict[str, float]]
    tier_improvements: dict[str, float]
    coverage: float | None
    active_drift: bool
    seed: int
    resamples: int

    def to_dict(self):
        return asdict(self)


def paired_bootstrap(improvements, seed=7, resamples=2000):
    values = np.asarray(improvements, dtype=float)
    if values.ndim != 2 or not values.shape[0] or not np.isfinite(values).all() or resamples < 1:
        raise ValueError("bootstrap requires a finite day-by-metric matrix and positive resamples")
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, len(values), size=(resamples, len(values)))
    means = values[indices].mean(axis=1)
    intervals = np.quantile(means, [0.025, 0.975], axis=0)
    return values.mean(axis=0), intervals[0], intervals[1]


def evaluate_promotion(champion_scores, challenger_scores, coverage, active_drift=False,
                       champion="champion", challenger="challenger", seed=7, resamples=2000):
    champion_scores, challenger_scores = list(champion_scores), list(challenger_scores)
    if coverage is not None and (not isfinite(coverage) or not 0 <= coverage <= 1):
        raise ValueError("coverage must lie in [0, 1] or be unavailable")
    reasons = []
    baseline = {row.day: row for row in champion_scores}
    candidate = {row.day: row for row in challenger_scores}
    paired_days = sorted(baseline.keys() & candidate.keys())
    if len(baseline) != len(champion_scores) or len(candidate) != len(challenger_scores):
        reasons.append("duplicate_days")
    if baseline.keys() != candidate.keys():
        reasons.append("different_label_days")
    shared_labels = all(baseline[d].label_key == candidate[d].label_key and
                        baseline[d].labelled_events == candidate[d].labelled_events for d in paired_days)
    if not shared_labels:
        reasons.append("different_delayed_labels")
    tiers = set().union(*(set(row.tier_costs) for row in champion_scores + challenger_scores))
    if any(set(row.tier_costs) != tiers for row in champion_scores + challenger_scores):
        reasons.append("different_cost_tiers")
    event_count = sum(baseline[day].labelled_events for day in paired_days)
    if not paired_days or (len(paired_days) < 30 and event_count < 100):
        reasons.append("insufficient_history")
    improvements, tier_improvements = {}, {}
    if paired_days and shared_labels:
        metrics = ("brier", "log_loss", "expected_cost")
        deltas = [[getattr(baseline[d], metric) - getattr(candidate[d], metric)
                   for metric in metrics] for d in paired_days]
        means, lower, upper = paired_bootstrap(deltas, seed, resamples)
        for index, metric in enumerate(metrics):
            improvements[metric] = {
                "mean": float(means[index]), "lower_95": float(lower[index]), "upper_95": float(upper[index]),
            }
            if lower[index] <= 0:
                reasons.append(f"no_significant_{metric}_improvement")
        if "different_cost_tiers" not in reasons:
            for tier in sorted(tiers):
                improvement = sum(baseline[d].tier_costs[tier] - candidate[d].tier_costs[tier]
                                  for d in paired_days) / len(paired_days)
                tier_improvements[tier] = improvement
                if improvement < -1e-12:
                    reasons.append(f"worse_tier:{tier}")
    if coverage is None:
        reasons.append("coverage_unavailable_on_paired_labels")
    elif not 0.87 - 1e-12 <= coverage <= 0.93 + 1e-12:
        reasons.append("coverage_outside_target_band")
    if active_drift:
        reasons.append("active_drift_alarm")
    return PromotionDecision(champion, challenger, not reasons, tuple(reasons), len(paired_days), event_count,
                             improvements, tier_improvements, coverage, bool(active_drift), seed, resamples)


def append_decision(path, decision, context=None):
    record = {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "decision": decision.to_dict(),
        "context": {} if context is None else context,
    }
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(payload)
