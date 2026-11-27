from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

from ..models import RawMessage

_SALT = "threatmap-author:"


def pseudonym(from_id: str | None) -> str | None:
    if not from_id:
        return None
    return "u" + hashlib.sha256((_SALT + from_id).encode()).hexdigest()[:8]


def _text(m: dict) -> str:
    t = m.get("text", "")
    if isinstance(t, str):
        return t
    return "".join(x if isinstance(x, str) else x.get("text", "") for x in t)


def read_export(path: str | Path, source: str, is_group: bool | None = None) -> Iterator[RawMessage]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    group = is_group if is_group is not None else "group" in data.get("type", "")
    for m in data.get("messages", []):
        if m.get("type") != "message":
            continue
        edited = int(m["edited_unixtime"]) if m.get("edited_unixtime") else None
        ts = int(m["date_unixtime"])
        yield RawMessage(
            source=source,
            msg_id=int(m["id"]),
            ts=ts,
            text=_text(m),
            reply_to=m.get("reply_to_message_id"),
            edited_ts=edited if edited and edited - ts > 60 else None,
            author=pseudonym(m.get("from_id")) if group else None,
        )


def merge_streams(*streams: Iterator[RawMessage]) -> list[RawMessage]:
    allm = [m for s in streams for m in s]
    allm.sort(key=lambda m: (m.ts, m.source, m.msg_id))
    return allm
