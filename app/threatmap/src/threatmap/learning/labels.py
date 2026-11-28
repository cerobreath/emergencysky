from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from math import isfinite

import numpy as np

ABSTAIN = -1


@dataclass(frozen=True)
class LabelVote:
    source: str
    item: tuple[str, str]
    timestamp: float
    label: int = 1

    def __post_init__(self):
        if self.label not in (0, 1) or not isfinite(self.timestamp):
            raise ValueError("votes require a binary label and a finite timestamp")


def source_dependence(votes, window_seconds=120, agreement_threshold=0.8, copy_weight=0.25):
    if window_seconds < 0 or not 0 <= agreement_threshold <= 1 or not 0 < copy_weight <= 1:
        raise ValueError("invalid copy-dependence settings")
    indexed = defaultdict(lambda: defaultdict(list))
    for vote in set(votes):
        indexed[vote.source][(vote.item, vote.label)].append(vote.timestamp)
    for groups in indexed.values():
        for times in groups.values():
            times.sort()
    result = {}
    for source, groups in sorted(indexed.items()):
        comparisons = []
        observations = sum(map(len, groups.values()))
        for other, other_groups in sorted(indexed.items()):
            if other == source:
                continue
            agreements = 0
            for key, times in groups.items():
                earlier = other_groups.get(key, [])
                for timestamp in times:
                    index = bisect_right(earlier, timestamp) - 1
                    if index < 0:
                        continue
                    delay = timestamp - earlier[index]
                    if delay <= window_seconds and (delay > 0 or other < source):
                        agreements += 1
            fraction = agreements / observations
            if fraction > agreement_threshold:
                comparisons.append({"source": other, "fraction": fraction, "agreements": agreements})
        result[source] = {
            "weight": copy_weight if comparisons else 1.0,
            "observations": observations,
            "copied_from": comparisons,
        }
    return result


def dawid_skene(labels, source_weights=None, confusion_prior=((2.0, 1.0), (1.0, 2.0)),
                class_prior=(1.0, 1.0), max_iterations=500, tolerance=1e-8):
    observations = np.asarray(labels)
    if observations.ndim != 2 or not observations.shape[0] or not observations.shape[1]:
        raise ValueError("labels must be a nonempty item-by-source matrix")
    if not np.isin(observations, [ABSTAIN, 0, 1]).all():
        raise ValueError("labels must be -1, 0 or 1")
    prior = np.asarray(confusion_prior, dtype=float)
    prevalence_prior = np.asarray(class_prior, dtype=float)
    if prior.shape != (2, 2) or not np.isfinite(prior).all() or (prior <= 0).any():
        raise ValueError("confusion_prior must contain four positive Dirichlet parameters")
    if prevalence_prior.shape != (2,) or not np.isfinite(prevalence_prior).all() or (prevalence_prior <= 0).any():
        raise ValueError("class_prior must contain two positive Dirichlet parameters")
    sources = observations.shape[1]
    weights = np.ones(sources) if source_weights is None else np.asarray(source_weights, dtype=float)
    if weights.shape != (sources,) or not np.isfinite(weights).all() or (weights <= 0).any() or (weights > 1).any():
        raise ValueError("source weights must lie in (0, 1]")
    if max_iterations < 1 or tolerance <= 0:
        raise ValueError("invalid EM stopping settings")
    masks = [(observations == value).astype(float) for value in (0, 1)]
    observed_items = (observations != ABSTAIN).any(axis=1)
    confusion = np.broadcast_to(prior / prior.sum(axis=1, keepdims=True), (sources, 2, 2)).copy()
    prevalence = prevalence_prior / prevalence_prior.sum()
    posterior = np.full((len(observations), 2), 0.5)
    converged = False

    def expectation():
        log_joint = np.broadcast_to(np.log(prevalence), posterior.shape).copy()
        for value, mask in enumerate(masks):
            log_joint += mask @ (np.log(confusion[:, :, value]) * weights[:, None])
        normalizer = np.logaddexp.reduce(log_joint, axis=1)
        return np.exp(log_joint - normalizer[:, None]), float(normalizer.sum())

    for _iteration in range(1, max_iterations + 1):
        updated, _ = expectation()
        delta = float(np.max(np.abs(updated - posterior)))
        posterior = updated
        counts = np.stack([mask.T @ posterior for mask in masks], axis=2)
        parameters = prior[None, :, :] + counts * weights[:, None, None]
        confusion = parameters / parameters.sum(axis=2, keepdims=True)
        prevalence_parameters = prevalence_prior + posterior[observed_items].sum(axis=0)
        prevalence = prevalence_parameters / prevalence_parameters.sum()
        if delta < tolerance:
            converged = True
            break
    posterior, log_likelihood = expectation()
    return {
        "posterior": posterior[:, 1],
        "sensitivity": confusion[:, 1, 1],
        "specificity": confusion[:, 0, 0],
        "confusion": confusion,
        "prevalence": float(prevalence[1]),
        "weights": weights,
        "iterations": _iteration,
        "converged": converged,
        "log_likelihood": log_likelihood,
        "update": "Dirichlet posterior mean with fractional EM counts",
    }
