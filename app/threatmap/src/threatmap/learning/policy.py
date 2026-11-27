from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from math import isfinite

from .promotion import evaluate_promotion

COST_LOSS = {"sensitive": 0.02, "standard": 0.10, "direct": 0.20}
TIERS = {"sensitive": "low", "standard": "medium", "direct": "high"}


def learning_enabled():
    return os.environ.get("LEARNING_ENABLED", "1") == "1"


@dataclass(frozen=True)
class TierPolicy:
    version: str = "tier-rules-v1"
    low_threshold: float = 0.02

    def __post_init__(self):
        if not self.version or not isfinite(self.low_threshold) or not 0.016 <= self.low_threshold <= 0.024:
            raise ValueError("low-tier threshold must stay within 20 percent of cost-loss")

    def threshold(self, sensitivity):
        return self.low_threshold if sensitivity == "sensitive" else COST_LOSS[sensitivity]


def policies(store):
    state = store.learning_state("policy", {}) if store is not None else {}
    champion = TierPolicy(**state.get("production", asdict(TierPolicy())))
    challenger = TierPolicy(**state.get("challenger", asdict(TierPolicy("low-cost-loss-120-v1", 0.024))))
    return champion, challenger


def promotion_gate(store, champion_scores, challenger_scores, coverage, ts, active_drift=False,
                   label_support=True):
    champion, challenger = policies(store)
    alarms = store.learning_state("alarms", {})
    active_drift = active_drift or any(alarms.get(name, False) for name in ("active", "drift", "changepoint"))
    decision = evaluate_promotion(champion_scores, challenger_scores, coverage, active_drift,
                                  champion.version, challenger.version)
    reasons = list(decision.reasons)
    if not label_support:
        reasons.append("independent_positive_and_negative_labels_required")
    if not learning_enabled():
        reasons.append("learning_disabled")
    if os.environ.get("LEARNING_PROMOTION", "0") != "1":
        reasons.append("promotion_not_enabled")
    if champion == challenger:
        reasons.append("no_challenger")
    promoted = not reasons
    if promoted:
        store.save_learning_state("policy", {
            "production": asdict(challenger), "challenger": asdict(champion),
            "previous": asdict(champion), "promoted_at": ts,
        })
    result = {**decision.to_dict(), "promote": promoted, "reasons": reasons}
    store.model_change("promotion", ts, result)
    return result


def rollback(store, ts):
    with store.db:
        if not store.db.in_transaction:
            store.db.execute("BEGIN IMMEDIATE")
        state = store.learning_state("policy", {})
        previous = state.get("previous")
        if previous is None:
            result = {"rolled_back": False, "reason": "no_previous_policy"}
        else:
            restored = TierPolicy(**previous)
            current = TierPolicy(**state["production"])
            store.save_learning_state("policy", {
                "production": asdict(restored), "challenger": asdict(current), "rolled_back_at": ts,
            })
            result = {"rolled_back": True, "production": asdict(restored), "previous": asdict(current)}
        store.model_change("rollback", ts, result)
    return result
