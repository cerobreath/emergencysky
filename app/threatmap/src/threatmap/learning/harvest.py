from __future__ import annotations

import csv
import json
import math
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import h3
import numpy as np

from ..confirmation import WORK_DIR
from ..config import CITY_LATLON, CITY_NAME, ROOT, SourceKind, sources_of_kind
from ..geo import haversine_km
from .labels import ABSTAIN, LabelVote, dawid_skene, source_dependence
from .online import fingerprint
from .sentinel import read_detections

KYIV = ZoneInfo("Europe/Kyiv")
OFFICIAL_STRIKES = Path(os.environ.get("OFFICIAL_STRIKES_CSV", ROOT / "var" / "official_strikes.csv"))
NEWS_DIR = Path(os.environ.get("NEWS_DIR", ROOT / "var" / "news"))
CITY = re.compile(r"Чернігов|Чернігів|Чернигов", re.I)
EXPLOSION = re.compile(r"вибух|прил[ьі]т|влучан|бахнул|бабах|гучно", re.I)
REGIONAL = re.compile(r"район[уі]?\b|област|громад", re.I)
NEWS_EXPLOSION = re.compile(r"(Чернігов\w*|у місті).{0,60}(вибух|чутно)|вибух\w*.{0,40}Чернігов", re.I | re.S)
NOT_REALTIME = re.compile(r"вчора|уночі|минулої|за добу|за минулу|підсумк|без загрози|навчальн", re.I)
SENTINEL_DIRS = (Path(os.environ.get("SENTINEL_DIR", ROOT / "var" / "sentinel")), WORK_DIR)
PLACE_MATCH_KM = 10
OUTCOME_MIN_CONFIDENCE = 0.3


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int((parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp())


def day_of(ts):
    return datetime.fromtimestamp(ts, KYIV).date().isoformat()


def nearest_place(places, latitude, longitude):
    distance, name = min(((haversine_km(latlon, (latitude, longitude)), name) for name, latlon in places.items()),
                         default=(math.inf, None))
    return name if distance <= PLACE_MATCH_KM else None


def satellite_evidence(directories, places, start, end):
    detections, summary = read_detections(directories)
    votes, outcomes, unmatched = [], {}, 0
    for detection in detections:
        item_ts = detection.event_ts if detection.event_ts is not None else detection.observed_ts
        if not start <= item_ts < end or detection.observed_ts >= end:
            continue
        place = nearest_place(places, detection.latitude, detection.longitude)
        if place is None:
            unmatched += 1
            continue
        votes.append(LabelVote(detection.source, (day_of(item_ts), place), detection.observed_ts))
        if detection.event_ts is None or detection.confidence < OUTCOME_MIN_CONFIDENCE:
            continue
        key = fingerprint([detection.source, detection.event_ts, round(detection.latitude, 4), round(detection.longitude, 4)])
        outcomes[key] = {
            "ts": detection.event_ts, "label": 1, "cell": h3.latlng_to_cell(detection.latitude, detection.longitude, 7),
            "latitude": detection.latitude, "longitude": detection.longitude, "source": detection.source,
            "independent": True, "precision": "satellite", "observed_ts": detection.observed_ts,
            "confidence": detection.confidence,
        }
    return votes, outcomes, {**summary, "votes": len(votes), "outcomes": len(outcomes), "unmatched": unmatched}


def harvest(store, start, end, ova_path=None, news_dir=None, sentinel_dirs=None):
    ova_path = Path(ova_path) if ova_path is not None else OFFICIAL_STRIKES
    news_dir = Path(news_dir) if news_dir is not None else NEWS_DIR
    news = set(sources_of_kind(SourceKind.NEWS))
    sentinel_dirs = SENTINEL_DIRS if sentinel_dirs is None else tuple(map(Path, sentinel_dirs))
    votes, outcomes, prior_items, historical = [], {}, set(), Counter()
    places = {CITY_NAME: CITY_LATLON}
    counts = Counter()

    def post(source, ts, text):
        if not start <= ts < end or source in {"threatmap", "bot", "alert"}:
            return
        counts[source] += 1
        if source in news:
            matches = len(text) <= 320 and NEWS_EXPLOSION.search(text) and not NOT_REALTIME.search(text)
        else:
            matches = CITY.search(text) and EXPLOSION.search(text) and not REGIONAL.search(text[:80])
        if not matches:
            return
        item = (day_of(ts), CITY_NAME)
        votes.append(LabelVote(source, item, ts))
        if source in news:
            prior_items.add(item)
            key = fingerprint([source, ts, CITY_NAME])
            outcomes[key] = {
                "ts": ts, "label": 1, "cell": h3.latlng_to_cell(*CITY_LATLON, 7),
                "latitude": CITY_LATLON[0], "longitude": CITY_LATLON[1], "source": source,
                "independent": True, "precision": "city_centre_proxy",
            }

    rows = store.q("SELECT source,ts,text FROM messages WHERE ts>=? AND ts<? ORDER BY ts", start, end)
    for row in rows:
        post(row["source"], row["ts"], row["text"] or "")
    for source in sorted(news):
        path = news_dir / f"{source}.jsonl"
        if not path.is_file():
            continue
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                post(source, timestamp(row["date"]), row.get("text") or "")
    ova_count = 0
    if ova_path.is_file():
        with ova_path.open(encoding="utf-8") as stream:
            for row in csv.DictReader(stream):
                ts = timestamp(row["post_utc"])
                if ts >= end or not row.get("place"):
                    continue
                if row.get("lat") and row.get("lon"):
                    places.setdefault(row["place"], (float(row["lat"]), float(row["lon"])))
                if ts < start:
                    historical[row["place"]] += 1
                    continue
                item = (day_of(ts), row["place"])
                votes.append(LabelVote("ova", item, ts))
                prior_items.add(item)
                ova_count += 1
    satellite_votes, satellite_outcomes, satellite = satellite_evidence(sentinel_dirs, places, start, end)
    votes += satellite_votes
    outcomes.update(satellite_outcomes)
    return sorted(set(votes), key=lambda vote: (vote.timestamp, vote.source, vote.item)), prior_items, historical, outcomes, {
        "stored_messages": len(rows), "posts_by_source": dict(counts), "ova_rows": ova_count,
        "ova_available": ova_path.is_file(), "news_available": news_dir.is_dir(), "sentinel": satellite,
    }


def fit_reliability(votes):
    sources = sorted({vote.source for vote in votes})
    items = sorted({vote.item for vote in votes})
    if not items:
        return {"items": 0, "sources": {}, "posteriors": [], "identifiability": "no_votes"}
    item_index = {item: index for index, item in enumerate(items)}
    source_index = {source: index for index, source in enumerate(sources)}
    matrix = np.full((len(items), len(sources)), ABSTAIN, dtype=int)
    for vote in votes:
        matrix[item_index[vote.item], source_index[vote.source]] = vote.label
    dependence = source_dependence(votes)
    weights = [dependence[source]["weight"] for source in sources]
    fitted = dawid_skene(matrix, weights)
    return {
        "items": len(items), "identifiability": "positive_only_prior_dependent_not_measured_accuracy",
        "converged": fitted["converged"], "iterations": fitted["iterations"],
        "sources": {source: {
            "sensitivity": float(fitted["sensitivity"][index]),
            "specificity": float(fitted["specificity"][index]), "dependence": dependence[source],
            "labelled_items": int((matrix[:, index] != ABSTAIN).sum()),
        } for index, source in enumerate(sources)},
        "posteriors": [{"day": item[0], "place": item[1], "probability": float(probability)}
                       for item, probability in zip(items, fitted["posterior"])],
    }
