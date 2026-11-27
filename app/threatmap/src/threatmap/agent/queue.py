from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass

from ..models import RawMessage
from ..store import Store

MAX_ATTEMPTS = 3


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


@dataclass
class Item:
    m: RawMessage
    text_hash: str
    reason: str
    edit_of: str | None
    city: bool
    attempts: int
    enq_ts: float


class AgentQueue:
    def __init__(self, store: Store):
        self.store = store

    def put(self, m: RawMessage, reason: str, edit_of: str | None, city: bool) -> bool:
        cur = self.store.db.execute(
            "INSERT OR IGNORE INTO agent_queue (msg_key, text_hash, status, attempts, city, enq_ts, updated_ts, msg, "
            "reason, edit_of) VALUES (?,?,'wait',0,?,?,?,?,?,?)",
            (m.key, text_hash(m.text), int(city), time.time(), time.time(),
             json.dumps(asdict(m), ensure_ascii=False), reason, edit_of))
        return cur.rowcount > 0

    def _items(self, where: str, *args) -> list[Item]:
        return [Item(RawMessage(**json.loads(r["msg"])), r["text_hash"], r["reason"], r["edit_of"], bool(r["city"]),
                     r["attempts"], r["enq_ts"])
                for r in self.store.q(f"SELECT * FROM agent_queue WHERE {where}", *args)]

    def take(self, limit: int) -> list[Item]:
        items = self._items("status = 'wait' ORDER BY city DESC, enq_ts LIMIT ?", limit)
        self._set(items, "status = 'run'")
        return items

    def done(self, items: list[Item], run_id: int | None) -> None:
        self._set(items, "status = 'done', run_id = ?, error = NULL", run_id)

    def failed(self, items: list[Item], run_id: int | None, error: str | None, transient: bool) -> list[Item]:
        gave_up = [] if transient else [i for i in items if i.attempts + 1 >= MAX_ATTEMPTS]
        again = [i for i in items if i not in gave_up]
        self._set(again, "status = 'wait', attempts = attempts + 1, run_id = ?, error = ?", run_id, error)
        self._set(gave_up, "status = 'failed', attempts = attempts + 1, run_id = ?, error = ?", run_id, error)
        return gave_up

    def recover(self) -> list[Item]:
        self.store.db.execute("UPDATE agent_queue SET status = 'wait' WHERE status = 'run'")
        return self._items("status = 'wait' ORDER BY enq_ts")

    def waiting(self) -> dict | None:
        r = self.store.q("SELECT MIN(enq_ts) oldest, MAX(city) city FROM agent_queue WHERE status = 'wait'")[0]
        return {"oldest": r["oldest"], "city": bool(r["city"])} if r["oldest"] is not None else None

    def waiting_since(self) -> float | None:
        return self.store.q("SELECT MIN(enq_ts) t FROM agent_queue WHERE status IN ('wait', 'run')")[0]["t"]

    def _set(self, items: list[Item], assign: str, *args) -> None:
        for i in items:
            self.store.db.execute(f"UPDATE agent_queue SET {assign}, updated_ts = ? WHERE msg_key = ? AND text_hash = ?",
                                  (*args, time.time(), i.m.key, i.text_hash))
