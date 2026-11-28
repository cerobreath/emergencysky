from __future__ import annotations

import json
import math
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from datetime import time as day_time

import numpy as np

from .drift import ADWIN, DDM
from .harvest import KYIV, day_of, fit_reliability, harvest
from .online import fingerprint, normalized_distance
from .policy import learning_enabled, policies, promotion_gate
from .prior import BayesianChangepoint, OnlineDirichlet
from .promotion import DailyScore

LOCATED_OUTCOMES = {"observed", "satellite"}


def update_prior(previous, items, historical, first_day, last_day):
    names = sorted(set(historical) | {place for _, place in items} | set(previous.get("names", [])))
    if not names:
        return {"names": [], "last_day": last_day, "active_alarm": previous.get("active_alarm", False)}
    floor = [previous.get("alpha0", {}).get(name, 0.5 + historical[name]) for name in names]
    alpha = [previous.get("alpha", {}).get(name, floor[index]) for index, name in enumerate(names)]
    prior = OnlineDirichlet(floor, alpha=alpha)
    detector = BayesianChangepoint(np.full(len(names), 0.5))
    checkpoint = previous.get("bocpd") if previous.get("names") == names else None
    if checkpoint:
        detector.run_probabilities = np.array(checkpoint["run_probabilities"])
        detector.parameters = np.array(checkpoint["parameters"])
        detector.days = checkpoint["days"]
        detector.alarm = previous.get("active_alarm", False)
        detector.short_run_probability = checkpoint["short_run_probability"]
    daily_counts = defaultdict(Counter)
    for day, place in items:
        daily_counts[day][place] += 1
    current = max(date.fromisoformat(first_day), date.fromisoformat(previous.get("last_day", first_day)) +
                  (timedelta(days=1) if "last_day" in previous else timedelta()))
    alarms, observed_days = [], []
    active = previous.get("active_alarm", False)
    while current.isoformat() <= last_day:
        counts = [daily_counts[current.isoformat()][name] for name in names]
        prior.update(counts)
        if any(counts):
            active = bool(detector.update(counts))
            observed_days.append(current.isoformat())
        else:
            detector.update(counts)
        if active:
            alarms.append(current.isoformat())
        current += timedelta(days=1)
    return {
        "names": names, "alpha0": dict(zip(names, floor, strict=True)), "alpha": dict(zip(names, map(float, prior.alpha), strict=True)),
        "probabilities": dict(zip(names, map(float, prior.probabilities), strict=True)), "last_day": last_day,
        "half_life_days": 180, "decay": prior.decay, "active_alarm": active,
        "alarm_days": alarms, "observed_days": observed_days,
        "bocpd": {"run_probabilities": detector.run_probabilities.tolist(),
                  "parameters": detector.parameters.tolist(), "days": detector.days,
                  "short_run_probability": detector.short_run_probability},
    }


def paired_scores(store, start, end):
    champion, challenger = policies(store)
    outcomes = []
    for row in store.q("SELECT id,ts,data FROM learning_outcomes WHERE ts>=? AND ts<? ORDER BY ts,id", start, end):
        value = json.loads(row["data"])
        if not value.get("independent") or value.get("source") in {"threatmap", "bot", "alert"}:
            continue
        if value.get("label") not in (0, 1):
            continue
        if any(old["cell"] == value["cell"] and old["label"] == value["label"] and
               abs(old["ts"] - row["ts"]) <= 600 for old in outcomes[-100:]):
            continue
        outcomes.append({**value, "id": row["id"], "ts": row["ts"]})
    indexed = defaultdict(list)
    for outcome in outcomes:
        indexed[outcome["cell"]].append(outcome)
    paired = defaultdict(list)
    seen = set()
    for row in store.q("SELECT ts,data FROM learning_shadow WHERE ts>=? AND ts<? ORDER BY ts,id", start, end):
        value = json.loads(row["data"])
        if value["production"]["version"] != champion.version or value["challenger"]["version"] != challenger.version:
            continue
        if (value["production"]["low_threshold"] != champion.low_threshold or
                value["challenger"]["low_threshold"] != challenger.low_threshold):
            continue
        matches = [outcome for outcome in indexed[value["cell"]] if 60 <= outcome["ts"] - row["ts"] <= 900]
        if not matches:
            continue
        outcome = matches[0]
        key = (value["track_id"], value["cell"], value["tier"], outcome["id"])
        if key in seen:
            continue
        seen.add(key)
        paired[day_of(row["ts"])].append((value, outcome))
    scores = [[], []]
    metrics = {}
    coverage, labels = [], set()
    for day, pairs in sorted(paired.items()):
        outcome_ids = sorted({outcome["id"] for _, outcome in pairs})
        label_key = fingerprint(outcome_ids)
        for value, outcome in pairs:
            labels.add(outcome["label"])
            if (outcome["label"] == 1 and outcome.get("precision") in LOCATED_OUTCOMES and
                    outcome.get("latitude") is not None and outcome.get("longitude") is not None):
                coverage.append(normalized_distance(value["ellipse"], outcome["latitude"], outcome["longitude"]) <= 1)
        for index, name in enumerate(("production", "challenger")):
            brier, log_loss = [], []
            costs = {"low": 0.0, "medium": 0.0, "high": 0.0}
            tier_counts = Counter()
            for value, outcome in pairs:
                action, label = int(value[name]["send"]), outcome["label"]
                brier.append((action - label) ** 2)
                probability = min(1 - 1e-6, max(1e-6, action))
                log_loss.append(-label * math.log(probability) - (1 - label) * math.log1p(-probability))
                costs[value["tier"]] += value["cost_loss"] * action + label * (1 - action)
                tier_counts[value["tier"]] += 1
            costs = {tier: cost / max(1, tier_counts[tier]) for tier, cost in costs.items()}
            score = DailyScore(day, float(np.mean(brier)), float(np.mean(log_loss)),
                               sum(costs.values()) / len(costs), costs, len(outcome_ids), label_key)
            scores[index].append(score)
            if index == 0:
                metrics[day] = {"brier": score.brier, "outcome_share": float(np.mean([o["label"] for _, o in pairs]))}
    return scores, float(np.mean(coverage)) if coverage else None, metrics, labels == {0, 1}


def drift_metrics(store, new_metrics, start, end):
    streams = store.learning_state("metrics", {})
    decisions = defaultdict(list)
    for row in store.q("SELECT ts,send FROM decisions WHERE ts>=? AND ts<?", start, end):
        decisions[day_of(row["ts"])].append(bool(row["send"]))
    for day, values in decisions.items():
        streams.setdefault("decision_action_rate", {})[day] = float(np.mean(values))
    for day, values in new_metrics.items():
        for name, value in values.items():
            streams.setdefault(name, {})[day] = value
    feedback = defaultdict(list)
    for row in store.q("SELECT ts,data FROM learning_feedback WHERE ts>=? AND ts<?", start, end):
        feedback[day_of(row["ts"])].append(not json.loads(row["data"])["covered"])
    for day, values in feedback.items():
        streams.setdefault("conformal_error", {})[day] = float(np.mean(values))
    reports = {}
    new_alarms = set()
    observed = set()
    previous = store.learning_state("drift", {})
    for name, values in streams.items():
        adwin, ddm = ADWIN(), DDM()
        daily = []
        old_values = {row["day"]: row["value"] for row in previous.get("streams", {}).get(name, {}).get("daily", [])}
        for day, value in sorted(values.items()):
            adwin_alarm = bool(adwin.update(value))
            ddm_alarm = bool(ddm.update(value))
            daily.append({"day": day, "value": value, "adwin": adwin_alarm, "ddm": ddm_alarm})
            if old_values.get(day) != value:
                observed.add(day)
                if adwin_alarm or ddm_alarm:
                    new_alarms.add(day)
        reports[name] = {"days": len(daily), "daily": daily, "adwin_mean": adwin.mean}
    return streams, {"streams": reports, "alarm_days": sorted(new_alarms),
                     "observed_days": sorted(observed),
                     "last_day": max([previous.get("last_day", ""), *observed]),
                     "limitations": ["Decision action rate is a policy diagnostic, not prediction accuracy.",
                                     "DDM on fractional daily means is a heuristic diagnostic."]}


def run_daily(store, now=None, ova_path=None, news_dir=None, sentinel_dirs=None):
    now = int(time.time()) if now is None else int(now)
    if not learning_enabled():
        return {"enabled": False, "status": "learning_disabled"}
    today = datetime.fromtimestamp(now, KYIV).date()
    end = int(datetime.combine(today, day_time(), KYIV).timestamp())
    first = today - timedelta(days=90)
    start = int(datetime.combine(first, day_time(), KYIV).timestamp())
    last_day = (today - timedelta(days=1)).isoformat()
    previous = store.learning_state("prior", {})
    if previous.get("last_day", "") > last_day:
        raise ValueError("daily learning cannot run before its saved checkpoint")
    votes, items, historical, outcomes, ingestion = harvest(store, start, end, ova_path, news_dir, sentinel_dirs)
    reliability = fit_reliability(votes)
    prior = update_prior(previous, items, historical, first.isoformat(), last_day)
    with store.db:
        if not store.db.in_transaction:
            store.db.execute("BEGIN IMMEDIATE")
        if not learning_enabled():
            return {"enabled": False, "status": "learning_disabled"}
        if store.learning_state("prior", {}) != previous:
            raise RuntimeError("daily learning checkpoint changed; retry the job")
        for key, value in outcomes.items():
            store.db.execute("INSERT OR IGNORE INTO learning_outcomes VALUES (?,?,?)",
                              (key, value["ts"], json.dumps(value, allow_nan=False)))
        scores, coverage, metrics, label_support = paired_scores(store, start, end)
        streams, drift = drift_metrics(store, metrics, start, end)
        alarms = store.learning_state("alarms", {"active": False, "clean_days": 0})
        alarm_days = set(drift["alarm_days"]) | set(prior.get("alarm_days", []))
        observed_days = set(drift["observed_days"])
        observed_days.update(prior.get("observed_days", []))
        for day in sorted(observed_days):
            if day in alarm_days:
                alarms.update(active=True, clean_days=0)
            elif alarms.get("active", False):
                alarms["clean_days"] = alarms.get("clean_days", 0) + 1
                if alarms["clean_days"] >= 7:
                    alarms.update(active=False, clean_days=0)
        if prior.get("active_alarm", False):
            alarms.update(active=True, clean_days=0)
        alarms.update(drift=bool(drift["alarm_days"]), changepoint=prior.get("active_alarm", False),
                      recovery_observations=7)
        store.save_learning_state("reliability", reliability)
        store.save_learning_state("prior", prior)
        store.save_learning_state("metrics", streams)
        store.save_learning_state("drift", drift)
        store.save_learning_state("alarms", alarms)
        store.model_change("labels", now, {"items": reliability["items"], "sources": reliability["sources"],
                                          "identifiability": reliability["identifiability"], "ingestion": ingestion})
        store.model_change("prior", now, {"probabilities": prior.get("probabilities", {}),
                                         "half_life_days": 180, "last_day": last_day,
                                         "active_changepoint": prior.get("active_alarm", False)})
        store.model_change("drift", now, {"alarm_days": drift["alarm_days"], "alarms": alarms,
                                         "streams": {name: report["days"] for name, report in drift["streams"].items()}})
        promotion = promotion_gate(store, *scores, coverage, now, alarms["active"], label_support)
        result = {
            "enabled": True, "period": [first.isoformat(), last_day], "ingestion": ingestion,
            "labels": {"items": reliability["items"], "sources": len(reliability["sources"])},
            "prior": {"places": len(prior["names"]), "active_changepoint": prior.get("active_alarm", False)},
            "drift": {"streams": len(drift["streams"]), "active_alarm": alarms["active"]},
            "promotion": promotion,
        }
        store.save_learning_state("last_run", {"ts": now, "result": result})
    return result
