from __future__ import annotations

import copy
import hashlib
import json
import math

from ..config import DATA_DIR
from ..geo import haversine_km, kinematics
from ..models import Valued
from ..warning import warning_ellipse
from .conformal import AdaptiveConformal
from .policy import COST_LOSS, TIERS, learning_enabled

SCORE_WINDOW = 1000


def offline_scale(data_dir=DATA_DIR):
    calibration = json.loads((data_dir / "aci_ellipse.json").read_text())
    if calibration["target_coverage"] != 0.9:
        raise ValueError("expected 90 percent calibration")
    scale = next(run["scale_90"] for run in calibration["aci"] if run["gamma"] == 0.005)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("invalid offline conformal scale")
    return scale


def bounded_scale(value, baseline):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return baseline
    return min(1.5 * baseline, max(0.8 * baseline, value))


def normalized_distance(ellipse, latitude, longitude):
    lat0, lon0 = ellipse["latitude_deg"], ellipse["longitude_deg"]
    distance = haversine_km((lat0, lon0), (latitude, longitude))
    lat1, lat2 = math.radians(lat0), math.radians(latitude)
    delta = math.radians(longitude - lon0)
    bearing = math.atan2(math.sin(delta) * math.cos(lat2),
                         math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta))
    angle = bearing - math.radians(ellipse["bearing_deg"])
    return math.hypot(distance * math.cos(angle) / ellipse["semi_major_km"],
                      distance * math.sin(angle) / ellipse["semi_minor_km"])


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def point_key(point):
    return fingerprint([point.msg_key, point.ts, point.lat, point.lon])


class OnlineConformal:
    def __init__(self, store, data_dir=DATA_DIR):
        self.store = store
        self.baseline = offline_scale(data_dir)

    @property
    def scale(self):
        state = self.store.learning_state("conformal", {})
        return bounded_scale(state.get("scale", self.baseline), self.baseline)

    def observe(self, track):
        if not learning_enabled() or track.last is None:
            return
        with self.store.learning_transaction():
            row = self.store.db.execute("SELECT data FROM learning_predictions WHERE track_id=?", (track.id,)).fetchone()
            prediction = json.loads(row[0]) if row else None
            if prediction is None:
                self._predict(track, len(track.points) - 1)
                return
            indices = [i for i, point in enumerate(track.points) if point_key(point) == prediction["point_key"]]
            start = indices[-1] + 1 if indices else 0
            for index in range(start, len(track.points)):
                point = track.points[index]
                delta = point.ts - prediction["ts"]
                if delta <= 0:
                    continue
                if delta <= prediction["ellipse"]["horizon_min"] * 60:
                    score = normalized_distance(prediction["ellipse"], point.lat, point.lon)
                    self._update(track.id, point_key(point), point.ts, score, prediction["scale"])
                prediction = self._predict(track, index)

    def _predict(self, track, index):
        point = track.points[index]
        snapshot = copy.copy(track)
        snapshot.points = track.points[:index + 1]
        if index < len(track.points) - 1:
            snapshot.speed, snapshot.heading, snapshot.speed_stated = Valued(), Valued(), Valued()
            if index:
                previous = track.points[index - 1]
                speed, heading = kinematics(previous.latlon, previous.ts, point.latlon, point.ts)
                if speed is not None:
                    snapshot.speed, snapshot.heading = Valued(speed, "computed"), Valued(heading, "computed")
        prediction = {"point_key": point_key(point), "ts": point.ts,
                      "ellipse": warning_ellipse(snapshot), "scale": self.scale}
        self.store.db.execute("INSERT OR REPLACE INTO learning_predictions VALUES (?,?)",
                              (track.id, json.dumps(prediction, allow_nan=False)))
        return prediction

    def _update(self, track_id, key, ts, score, prediction_scale):
        if not learning_enabled() or not math.isfinite(score):
            return
        state = self.store.learning_state("conformal", {})
        model = AdaptiveConformal()
        model.alpha = state.get("alpha_t", model.alpha)
        model.history = state.get("scores", [])[-SCORE_WINDOW:]
        model.evaluated, model.misses = state.get("evaluated", 0), state.get("misses", 0)
        missed = model.update(score, scale=prediction_scale)
        model.history = model.history[-SCORE_WINDOW:]
        scale = bounded_scale(model.scale if len(model.history) >= model.warmup else self.baseline, self.baseline)
        feedback = {"score": score, "covered": not missed, "prediction_scale": prediction_scale}
        inserted = self.store.db.execute("INSERT OR IGNORE INTO learning_feedback VALUES (?,?,?,?)",
                                         (track_id, key, ts, json.dumps(feedback, allow_nan=False))).rowcount
        if not inserted:
            return
        state = {"alpha_t": model.alpha, "scores": model.history, "scale": scale,
                 "evaluated": model.evaluated, "misses": model.misses, "window": SCORE_WINDOW}
        self.store.save_learning_state("conformal", state)
        self.store.model_change("conformal", ts, {**feedback, "alpha_t": model.alpha, "scale": scale,
                                                  "window_size": len(model.history)}, f"track:{track_id}")


def record_shadow(store, track, subscriber, now, ellipse, champion, challenger, production, candidate, cell):
    if not learning_enabled():
        return
    identity = [track.id, subscriber.chat_id, len(track.points), track.updated_ts,
                subscriber.latitude, subscriber.longitude, subscriber.sensitivity,
                subscriber.quiet_start, subscriber.quiet_end, champion.version, challenger.version, ellipse,
                production.send, candidate.send]
    payload = {
        "track_id": track.id, "cell": cell, "tier": TIERS[subscriber.sensitivity],
        "cost_loss": COST_LOSS[subscriber.sensitivity], "ellipse": ellipse,
        "production": {**champion.__dict__, "send": bool(production.send)},
        "challenger": {**challenger.__dict__, "send": bool(candidate.send)},
        "forecast_kind": "binary_policy_action_not_calibrated_probability",
    }
    store.db.execute("INSERT OR IGNORE INTO learning_shadow VALUES (?,?,?)",
                      (fingerprint(identity), now, json.dumps(payload, allow_nan=False)))
