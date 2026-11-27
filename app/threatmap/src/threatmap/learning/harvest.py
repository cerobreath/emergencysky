from __future__ import annotations

import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import h3
import numpy as np

from ..config import CITY_LATLON, CITY_NAME, ROOT
from .labels import ABSTAIN, LabelVote, dawid_skene, source_dependence
from .online import fingerprint

KYIV = ZoneInfo("Europe/Kyiv")
PROJECT = ROOT.parent.parent
NEWS = {"news_a", "news_b", "news_c", "news_d", "news_e"}
CITY = re.compile(r"Чернігов|Чернігів|Чернигов", re.I)
EXPLOSION = re.compile(r"вибух|прил[ьі]т|влучан|бахнул|бабах|гучно", re.I)
REGIONAL = re.compile(r"район[уі]?\b|област|громад", re.I)
NEWS_EXPLOSION = re.compile(r"(Чернігов\w*|у місті).{0,60}(вибух|чутно)|вибух\w*.{0,40}Чернігов", re.I | re.S)
NOT_REALTIME = re.compile(r"вчора|уночі|минулої|за добу|за минулу|підсумк|без загрози|навчальн", re.I)


def timestamp(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int((parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp())


def day_of(ts):
    return datetime.fromtimestamp(ts, KYIV).date().isoformat()


def harvest(store, start, end, ova_path=None, news_dir=None):
    ova_path = Path(ova_path) if ova_path is not None else PROJECT / "model/chernihiv/out/strike_events_ova.csv"
    news_dir = Path(news_dir) if news_dir is not None else PROJECT / "data/telegram"
    votes, outcomes, prior_items, historical = [], {}, set(), Counter()
    counts = Counter()

    def post(source, ts, text):
        if not start <= ts < end or source in {"threatmap", "bot", "alert"}:
            return
        counts[source] += 1
        if source in NEWS:
            matches = len(text) <= 320 and NEWS_EXPLOSION.search(text) and not NOT_REALTIME.search(text)
        else:
            matches = CITY.search(text) and EXPLOSION.search(text) and not REGIONAL.search(text[:80])
        if not matches:
            return
        item = (day_of(ts), CITY_NAME)
        votes.append(LabelVote(source, item, ts))
        if source in NEWS:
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
    for source in sorted(NEWS):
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
                if ts < start:
                    historical[row["place"]] += 1
                    continue
                item = (day_of(ts), row["place"])
                votes.append(LabelVote("ova", item, ts))
                prior_items.add(item)
                ova_count += 1
    return sorted(set(votes), key=lambda vote: (vote.timestamp, vote.source, vote.item)), prior_items, historical, outcomes, {
        "stored_messages": len(rows), "posts_by_source": dict(counts), "ova_rows": ova_count,
        "ova_available": ova_path.is_file(), "news_available": news_dir.is_dir(),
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
