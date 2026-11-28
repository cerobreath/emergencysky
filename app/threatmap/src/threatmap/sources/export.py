from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path

from ..models import RawMessage

_SALT = "threatmap-author:"
_EDIT_GRACE_S = 60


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
            edited_ts=edited if edited and edited - ts > _EDIT_GRACE_S else None,
            author=pseudonym(m.get("from_id")) if group else None,
        )


def _iso_ts(value: str | None) -> int | None:
    return int(datetime.fromisoformat(value).timestamp()) if value else None


def read_jsonl(path: str | Path, source: str) -> Iterator[RawMessage]:
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            m = json.loads(line)
            text = m.get("text") or ""
            if not text:
                continue
            ts = _iso_ts(m["date"])
            assert ts is not None
            edited = _iso_ts(m.get("edit_date"))
            yield RawMessage(
                source=source,
                msg_id=int(m["id"]),
                ts=ts,
                text=text,
                reply_to=m.get("reply_to"),
                edited_ts=edited if edited and edited - ts > _EDIT_GRACE_S else None,
                author=None,
            )


def discover_sources(root: str | Path) -> list[str]:
    root = Path(root)
    if not root.is_dir():
        return []
    desktop = {path.parent.name for path in root.glob("*/result.json")}
    dumps = {path.stem for path in root.glob("*.jsonl")}
    return sorted(desktop | dumps)


def export_path(root: str | Path, source: str) -> Path | None:
    root = Path(root)
    desktop = root / source / "result.json"
    if desktop.exists():
        return desktop
    dump = root / f"{source}.jsonl"
    return dump if dump.exists() else None


def load_exports(root: str | Path, sources: Iterable[str] | None = None) -> list[RawMessage]:
    streams = []
    for source in sources or discover_sources(root):
        path = export_path(root, source)
        if path is not None:
            streams.append(read_jsonl(path, source) if path.suffix == ".jsonl" else read_export(path, source))
    return merge_streams(*streams)


def merge_streams(*streams: Iterator[RawMessage]) -> list[RawMessage]:
    allm = [m for s in streams for m in s]
    allm.sort(key=lambda m: (m.ts, m.source, m.msg_id))
    return allm
