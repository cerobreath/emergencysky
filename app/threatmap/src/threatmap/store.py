from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    source TEXT, msg_id INTEGER, ts INTEGER, edited_ts INTEGER, reply_to INTEGER, author TEXT,
    text TEXT, received_ts INTEGER, kept INTEGER, filter_reason TEXT, kind TEXT, parser TEXT,
    PRIMARY KEY (source, msg_id)
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY, source TEXT, msg_id INTEGER, ts INTEGER, track_id INTEGER,
    types TEXT, type_evidence TEXT, count INTEGER, status TEXT, places TEXT,
    speed TEXT, altitude TEXT, method TEXT, hedge INTEGER, city_threat INTEGER
);
CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY, created_ts INTEGER, updated_ts INTEGER, types TEXT, status TEXT,
    last_lat REAL, last_lon REAL, speed REAL, heading REAL, sources TEXT, closed INTEGER, alerted INTEGER
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY, ts INTEGER, track_id INTEGER, send INTEGER, reason TEXT, features TEXT, text TEXT
);
CREATE TABLE IF NOT EXISTS sent (
    id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, ref_id INTEGER, chat_msg_id INTEGER, text TEXT, edited_ts INTEGER
);
CREATE TABLE IF NOT EXISTS explosions (
    id INTEGER PRIMARY KEY, ts INTEGER, status TEXT, hedged INTEGER, with_warning INTEGER,
    alert_track_id INTEGER, msg_keys TEXT, updated_ts INTEGER
);
CREATE TABLE IF NOT EXISTS official_alerts (
    ts INTEGER, source TEXT, msg_id INTEGER, district TEXT, active INTEGER, level TEXT, threat TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY, ts INTEGER, task TEXT, provider TEXT, model TEXT, prompt_version TEXT,
    source TEXT, msg_key TEXT, in_uncached INTEGER, in_cached INTEGER, out_tokens INTEGER,
    cost_usd REAL, latency_ms INTEGER, ok INTEGER, retries INTEGER, used INTEGER
);
CREATE TABLE IF NOT EXISTS pipeline_events (
    msg_key TEXT, stage TEXT, ts REAL, post_ts INTEGER, via TEXT
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY, ts INTEGER, wall_ts REAL, msg_keys TEXT, reason TEXT, prompt_version TEXT,
    rounds INTEGER, calls INTEGER, rejected INTEGER, ok INTEGER, error TEXT, cost_usd REAL, model TEXT,
    ms INTEGER, summary TEXT, ops INTEGER
);
CREATE TABLE IF NOT EXISTS agent_calls (
    run_id INTEGER, round INTEGER, name TEXT, args TEXT, result TEXT, ok INTEGER, ms INTEGER
);
CREATE INDEX IF NOT EXISTS ix_messages_ts ON messages(ts);
CREATE INDEX IF NOT EXISTS ix_agent_calls_run ON agent_calls(run_id);
CREATE INDEX IF NOT EXISTS ix_decisions_ts ON decisions(ts);
CREATE INDEX IF NOT EXISTS ix_llm_ts ON llm_calls(ts);
CREATE INDEX IF NOT EXISTS ix_events_key ON pipeline_events(msg_key);
"""

MIGRATIONS = {
    2: """
CREATE TABLE IF NOT EXISTS agent_state (id INTEGER PRIMARY KEY, saved_ts REAL, data TEXT);
CREATE TABLE IF NOT EXISTS agent_queue (
    msg_key TEXT, text_hash TEXT, status TEXT, run_id INTEGER, attempts INTEGER DEFAULT 0, city INTEGER,
    enq_ts REAL, updated_ts REAL, msg TEXT, reason TEXT, edit_of TEXT, error TEXT,
    PRIMARY KEY (msg_key, text_hash)
);
CREATE INDEX IF NOT EXISTS ix_agent_queue_status ON agent_queue(status, city, enq_ts);
""",
    3: """
CREATE TABLE IF NOT EXISTS agent_track_points (
    id INTEGER PRIMARY KEY, run_id INTEGER, track_id INTEGER, ts INTEGER, lat REAL, lon REAL, place TEXT,
    zone_km REAL, source TEXT, msg_key TEXT, merged_from INTEGER, removed_run INTEGER
);
CREATE INDEX IF NOT EXISTS ix_atp_track ON agent_track_points(track_id, ts);
CREATE TABLE IF NOT EXISTS agent_track_changes (
    id INTEGER PRIMARY KEY, run_id INTEGER, ts INTEGER, track_id INTEGER, kind TEXT, other_id INTEGER,
    msg_key TEXT, data TEXT
);
CREATE INDEX IF NOT EXISTS ix_atc_track ON agent_track_changes(track_id, ts);
CREATE INDEX IF NOT EXISTS ix_atc_run ON agent_track_changes(run_id);
""",
    4: """
ALTER TABLE agent_runs ADD COLUMN fingerprint TEXT;
ALTER TABLE llm_calls ADD COLUMN fingerprint TEXT;
CREATE TABLE IF NOT EXISTS agent_replays (id INTEGER PRIMARY KEY, ts INTEGER, fingerprint TEXT, raid TEXT, metrics TEXT);
""",
    5: """
CREATE TABLE IF NOT EXISTS bot_state (key TEXT PRIMARY KEY, value TEXT);
""",
    6: """
CREATE TABLE IF NOT EXISTS bot_users (
    chat_id INTEGER PRIMARY KEY, role TEXT NOT NULL DEFAULT 'user', name TEXT, joined_ts INTEGER,
    active INTEGER NOT NULL DEFAULT 1, live_msg_id INTEGER, live_view TEXT NOT NULL DEFAULT 'auto',
    had_targets INTEGER NOT NULL DEFAULT 0
);
""",
    7: """
ALTER TABLE bot_users ADD COLUMN menu TEXT;
CREATE TRIGGER IF NOT EXISTS bot_users_role_insert BEFORE INSERT ON bot_users
WHEN NEW.role NOT IN ('admin', 'user') BEGIN SELECT RAISE(ABORT, 'role must be admin or user'); END;
CREATE TRIGGER IF NOT EXISTS bot_users_role_update BEFORE UPDATE OF role ON bot_users
WHEN NEW.role NOT IN ('admin', 'user') BEGIN SELECT RAISE(ABORT, 'role must be admin or user'); END;
""",
}
MIGRATIONS[8] = """
ALTER TABLE bot_users ADD COLUMN latitude REAL CHECK(latitude BETWEEN -90 AND 90);
ALTER TABLE bot_users ADD COLUMN longitude REAL CHECK(longitude BETWEEN -180 AND 180);
ALTER TABLE bot_users ADD COLUMN h3_r10 TEXT;
ALTER TABLE bot_users ADD COLUMN hromada_pcode TEXT;
ALTER TABLE bot_users ADD COLUMN sensitivity TEXT NOT NULL DEFAULT 'standard'
    CHECK(sensitivity IN ('sensitive', 'standard', 'direct'));
ALTER TABLE bot_users ADD COLUMN quiet_start TEXT;
ALTER TABLE bot_users ADD COLUMN quiet_end TEXT;
ALTER TABLE bot_users ADD COLUMN last_alert_ts INTEGER;
CREATE TABLE subscriber_deliveries (
    chat_id INTEGER NOT NULL REFERENCES bot_users(chat_id), track_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL, revision INTEGER NOT NULL CHECK(revision >= 1),
    ended INTEGER NOT NULL DEFAULT 0, fingerprint TEXT NOT NULL, updated_ts INTEGER NOT NULL,
    PRIMARY KEY(chat_id, track_id)
);
CREATE INDEX ix_subscribers_h3 ON bot_users(h3_r10) WHERE active=1;
"""
MIGRATIONS[9] = """
CREATE TABLE confirmation_events (
    event_utc TEXT NOT NULL, area TEXT NOT NULL, event TEXT NOT NULL,
    PRIMARY KEY(event_utc, area)
);
ALTER TABLE subscriber_deliveries ADD COLUMN warned_ts INTEGER;
UPDATE subscriber_deliveries SET warned_ts=updated_ts WHERE ended=0;
"""
MIGRATIONS[10] = """
CREATE TABLE learning_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE model_changes (
    id TEXT PRIMARY KEY, ts INTEGER NOT NULL, type TEXT NOT NULL, event TEXT NOT NULL
);
CREATE INDEX ix_model_changes_type_ts ON model_changes(type, ts);
CREATE TABLE learning_predictions (track_id INTEGER PRIMARY KEY, data TEXT NOT NULL);
CREATE TABLE learning_feedback (
    track_id INTEGER NOT NULL, point_key TEXT NOT NULL, ts INTEGER NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY(track_id, point_key)
);
CREATE INDEX ix_learning_feedback_ts ON learning_feedback(ts);
CREATE TABLE learning_shadow (id TEXT PRIMARY KEY, ts INTEGER NOT NULL, data TEXT NOT NULL);
CREATE INDEX ix_learning_shadow_ts ON learning_shadow(ts);
CREATE TABLE learning_outcomes (id TEXT PRIMARY KEY, ts INTEGER NOT NULL, data TEXT NOT NULL);
CREATE INDEX ix_learning_outcomes_ts ON learning_outcomes(ts);
"""
SCHEMA_VERSION = max(MIGRATIONS)


def _j(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self._migrate(str(path))

    def _migrate(self, path: str) -> None:
        v = self.db.execute("PRAGMA user_version").fetchone()[0]
        if v > SCHEMA_VERSION:
            log.warning("%s: schema v%d is newer than this code (v%d)", path, v, SCHEMA_VERSION)
            return
        if v == SCHEMA_VERSION:
            return
        has_data = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone()
        if has_data and path != ":memory:":
            bak = f"{path}.pre-v{SCHEMA_VERSION}.bak"
            dst = sqlite3.connect(bak)
            self.db.backup(dst)
            dst.close()
            log.info("%s: schema v%d -> v%d, backup %s", path, v, SCHEMA_VERSION, bak)
        steps = ([(1, SCHEMA)] if v < 1 else []) + [(n, MIGRATIONS[n]) for n in range(max(v, 1) + 1, SCHEMA_VERSION + 1)]
        for n, sql in steps:
            try:
                self.db.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {n};\nCOMMIT;")
            except sqlite3.Error:
                if self.db.in_transaction:
                    self.db.execute("ROLLBACK")
                raise

    def commit(self) -> None:
        self.db.commit()

    @contextmanager
    def learning_transaction(self):
        self.db.execute("SAVEPOINT learning_write")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK TO learning_write")
            self.db.execute("RELEASE learning_write")
            raise
        self.db.execute("RELEASE learning_write")

    def learning_state(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM learning_state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def save_learning_state(self, key: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO learning_state VALUES (?,?)",
                        (key, json.dumps(value, ensure_ascii=False, allow_nan=False)))

    def model_change(self, kind: str, ts: int, data: dict, subject: str = "learning") -> dict:
        event = {
            "specversion": "1.0", "id": str(uuid4()), "source": "threatmap",
            "type": f"ua.chernihiv.model.{kind}.v1", "subject": subject,
            "time": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
            "datacontenttype": "application/json", "data": data,
        }
        payload = json.dumps(event, ensure_ascii=False, allow_nan=False)
        self.db.execute("INSERT INTO model_changes VALUES (?,?,?,?)", (event["id"], ts, event["type"], payload))
        return event

    def delivery(self, chat_id: int, track_id: int):
        return self.db.execute(
            "SELECT * FROM subscriber_deliveries WHERE chat_id=? AND track_id=?", (chat_id, track_id),
        ).fetchone()

    def save_delivery(self, chat_id: int, track_id: int, message_id: int, revision: int,
                      ended: bool, fingerprint: str, ts: int) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO subscriber_deliveries "
                "(chat_id,track_id,message_id,revision,ended,fingerprint,updated_ts,warned_ts) "
                "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(chat_id,track_id) DO UPDATE SET "
                "message_id=excluded.message_id,revision=excluded.revision,ended=excluded.ended,"
                "fingerprint=excluded.fingerprint,updated_ts=excluded.updated_ts,"
                "warned_ts=COALESCE(excluded.warned_ts,subscriber_deliveries.warned_ts)",
                (chat_id, track_id, message_id, revision, int(ended), fingerprint, ts, None if ended else ts),
            )
            if revision == 1:
                self.db.execute("UPDATE bot_users SET last_alert_ts=? WHERE chat_id=?", (ts, chat_id))

    def confirmation(self, event_utc: str, area: str) -> dict | None:
        row = self.db.execute(
            "SELECT event FROM confirmation_events WHERE event_utc=? AND area=?", (event_utc, area),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def save_confirmation(self, event: dict) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO confirmation_events VALUES (?,?,?)",
                (event["data"]["event_utc"], event["data"]["area"], _j(event)),
            )

    def save_message(self, m, kept: bool, reason: str, kind: str | None, parser: str | None) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (m.source, m.msg_id, m.ts, m.edited_ts, m.reply_to, m.author, m.text, m.received_ts,
             int(kept), reason, kind, parser),
        )

    def save_observation(self, m, obs, track_id: int | None) -> None:
        places = [{"raw": p.raw, "role": p.role.value, "name": p.name, "alt": p.alternatives,
                   "lat": p.lat, "lon": p.lon} for p in obs.places]
        self.db.execute(
            "INSERT INTO observations (source,msg_id,ts,track_id,types,type_evidence,count,status,places,speed,"
            "altitude,method,hedge,city_threat) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (m.source, m.msg_id, m.ts, track_id, _j(obs.type_candidates), obs.type_evidence, obs.count,
             obs.status.value, _j(places), _j(obs.speed_kmh.value), _j(obs.altitude.value), obs.method,
             int(obs.hedge), int(obs.city_threat_explicit)),
        )

    def save_track(self, t) -> None:
        last = t.last
        self.db.execute(
            "INSERT OR REPLACE INTO tracks VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (t.id, t.created_ts, t.updated_ts, _j(t.type_candidates), t.status.value,
             last.lat if last else None, last.lon if last else None,
             t.speed.value if t.speed.known else None, t.heading.value if t.heading.known else None,
             _j(sorted(t.source_hits)), int(t.closed), int(t.alerted)),
        )

    def save_decision(self, d) -> None:
        self.db.execute(
            "INSERT INTO decisions (ts,track_id,send,reason,features,text) VALUES (?,?,?,?,?,?)",
            (d.ts, d.track_id, int(d.send), d.reason, _j(d.features), d.text),
        )

    def save_sent(self, ts: int, kind: str, ref_id: int, chat_msg_id: int | None, text: str) -> None:
        self.db.execute(
            "INSERT INTO sent (ts,kind,ref_id,chat_msg_id,text) VALUES (?,?,?,?,?)",
            (ts, kind, ref_id, chat_msg_id, text),
        )

    def save_explosion(self, e) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO explosions VALUES (?,?,?,?,?,?,?,?)",
            (e.id, e.ts, e.status.value, int(e.hedged), int(e.with_warning), e.alert_track_id,
             _j(e.msg_keys), e.updated_ts),
        )

    def save_official(self, m, info: dict) -> None:
        self.db.execute(
            "INSERT INTO official_alerts VALUES (?,?,?,?,?,?,?)",
            (m.ts, m.source, m.msg_id, info.get("district"), int(info.get("active", False)),
             info.get("level"), info.get("threat")),
        )

    def save_llm_call(self, **row) -> None:
        cols = ",".join(row)
        self.db.execute(f"INSERT INTO llm_calls ({cols}) VALUES ({','.join('?' * len(row))})", tuple(row.values()))

    def stage(self, msg_key: str, stage: str, ts: float, post_ts: int | None = None, via: str | None = None) -> None:
        self.db.execute("INSERT INTO pipeline_events VALUES (?,?,?,?,?)", (msg_key, stage, ts, post_ts, via))

    def set_kv(self, key: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO bot_state VALUES (?,?)", (key, _j(value)))
        self.db.commit()

    def get_kv(self, key: str, default=None):
        row = self.db.execute("SELECT value FROM bot_state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def q(self, sql: str, *args) -> list[sqlite3.Row]:
        return list(self.db.execute(sql, args))
