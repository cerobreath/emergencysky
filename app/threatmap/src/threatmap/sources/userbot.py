from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import Awaitable, Callable

from ..models import RawMessage

log = logging.getLogger(__name__)
POLL_EVERY_S = 5.0
EXIT_UNAUTHORIZED = 3
_SALT = "threatmap-author:"


def _pseudonym(sender_id) -> str | None:
    if sender_id is None:
        return None
    return "u" + hashlib.sha256((_SALT + f"user{sender_id}").encode()).hexdigest()[:8]


class UserbotSource:
    def __init__(self, api_id: int, api_hash: str, session: str, sources: dict[str, str],
                 on_message: Callable[[RawMessage], Awaitable[None]], session_string: str | None = None,
                 resume: dict[str, int] | None = None):
        try:
            from telethon import TelegramClient, events
        except ImportError as e:
            raise SystemExit("Install the live extra: uv pip install -e '.[live]'") from e
        from telethon import TelegramClient
        from telethon.sessions import StringSession

        sess = StringSession(session_string) if session_string else session
        self.client = TelegramClient(sess, api_id, api_hash)
        self.sources = sources
        self.on_message = on_message
        self.resume = resume or {}
        self.entity_to_key: dict[int, str] = {}
        self.last_id: dict[str, int] = {}
        self.seen: set[tuple[str, int, int | None]] = set()

    def _to_raw(self, key: str, msg, is_group: bool, via: str | None = None) -> RawMessage:
        edit = int(msg.edit_date.timestamp()) if getattr(msg, "edit_date", None) else None
        return RawMessage(
            source=key,
            msg_id=msg.id,
            ts=int(msg.date.timestamp()),
            text=msg.message or "",
            reply_to=getattr(msg, "reply_to_msg_id", None),
            edited_ts=edit,
            author=_pseudonym(msg.sender_id) if is_group else None,
            received_ts=int(time.time()),
            via=via,
        )

    async def _emit(self, key: str, msg, is_group: bool, via: str | None = None) -> None:
        raw = self._to_raw(key, msg, is_group, via)
        sig = (key, raw.msg_id, raw.edited_ts)
        if sig in self.seen:
            return
        self.seen.add(sig)
        self.last_id[key] = max(self.last_id.get(key, 0), raw.msg_id)
        await self.on_message(raw)

    async def start(self) -> None:
        from telethon import events

        from telethon import utils

        await self.client.connect()
        if not await self.client.is_user_authorized():
            log.error("Telegram session is not authorized: refresh TG_SESSION_STRING / TG_SESSION")
            raise SystemExit(EXIT_UNAUTHORIZED)
        await self.client.get_dialogs()
        groups: set[str] = set()
        for key, ref in self.sources.items():
            ent = await self.client.get_entity(int(ref) if ref.lstrip("-").isdigit() else ref)
            self.entity_to_key[utils.get_peer_id(ent)] = key
            if getattr(ent, "megagroup", False):
                groups.add(key)
            last = await self.client.get_messages(ent, limit=1)
            newest = last[0].id if last else 0
            self.last_id[key] = min(self.resume.get(key, newest), newest)
            log.info("source %s -> %s (last id %s, catching up %s)", key, getattr(ent, "title", ref), newest,
                     newest - self.last_id[key])
        self.groups = groups
        chats = list(self.entity_to_key)

        @self.client.on(events.NewMessage(chats=chats))
        async def _new(ev):
            key = self._key_for(ev.chat_id)
            await self._emit(key, ev.message, key in self.groups, "push")

        @self.client.on(events.MessageEdited(chats=chats))
        async def _edit(ev):
            key = self._key_for(ev.chat_id)
            await self._emit(key, ev.message, key in self.groups, "edit")

    def _key_for(self, chat_id: int) -> str:
        return self.entity_to_key.get(chat_id, "unknown")

    async def poll_forever(self) -> None:
        from telethon.errors import FloodWaitError

        while True:
            for eid, key in self.entity_to_key.items():
                try:
                    msgs = await self.client.get_messages(eid, limit=20, min_id=self.last_id.get(key, 0),
                                                          reverse=True)
                    for m in sorted(msgs, key=lambda x: x.id):
                        await self._emit(key, m, key in self.groups, "poll")
                except FloodWaitError as e:
                    log.warning("FLOOD_WAIT %ss on %s", e.seconds, key)
                    await asyncio.sleep(e.seconds + 1)
                except Exception:
                    log.exception("poll %s failed", key)
            await asyncio.sleep(POLL_EVERY_S)

    async def run(self) -> None:
        await self.start()
        await asyncio.gather(self.client.run_until_disconnected(), self.poll_forever())
