from __future__ import annotations

import math
import time
from dataclasses import dataclass

import h3

from .store import Store

ADMIN, USER = "admin", "user"
_COLS = {"role": "role", "name": "name", "active": "active", "msg_id": "live_msg_id", "view": "live_view",
         "had_targets": "had_targets", "menu": "menu", "latitude": "latitude", "longitude": "longitude",
         "h3_r10": "h3_r10", "hromada_pcode": "hromada_pcode", "sensitivity": "sensitivity",
         "quiet_start": "quiet_start", "quiet_end": "quiet_end", "last_alert_ts": "last_alert_ts"}


@dataclass
class User:
    chat_id: int
    role: str = USER
    name: str = ""
    active: bool = True
    msg_id: int | None = None
    view: str = "auto"
    had_targets: bool = False
    menu: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    h3_r10: str | None = None
    hromada_pcode: str | None = None
    sensitivity: str = "standard"
    quiet_start: str | None = None
    quiet_end: str | None = None
    last_alert_ts: int | None = None

    @property
    def admin(self) -> bool:
        return self.role == ADMIN


class Users:
    def __init__(self, store: Store, admin_chat: int | str):
        self.store, self.admin_chat = store, int(admin_chat)
        if self.get(self.admin_chat) is None:
            st = store.get_kv("live_map") or {}
            self._insert(self.admin_chat, "")
            self.update(self.admin_chat, msg_id=st.get("msg_id"), view=st.get("view", "auto"),
                        had_targets=bool(st.get("had_targets")))
        self.update(self.admin_chat, role=ADMIN, active=True)

    def _user(self, r) -> User:
        role = ADMIN if r["chat_id"] == self.admin_chat else r["role"]
        return User(r["chat_id"], role, r["name"] or "", bool(r["active"]), r["live_msg_id"], r["live_view"],
                    bool(r["had_targets"]), r["menu"], r["latitude"], r["longitude"], r["h3_r10"],
                    r["hromada_pcode"], r["sensitivity"], r["quiet_start"], r["quiet_end"], r["last_alert_ts"])

    def _select(self, where: str = "1", *args) -> list[User]:
        sql = f"SELECT * FROM bot_users WHERE {where} ORDER BY chat_id=? DESC, joined_ts, chat_id"
        return [self._user(r) for r in self.store.q(sql, *args, self.admin_chat)]

    def _insert(self, chat: int, name: str) -> None:
        self.store.db.execute("INSERT OR IGNORE INTO bot_users (chat_id, name, joined_ts) VALUES (?,?,?)",
                              (chat, name, int(time.time())))
        self.store.db.commit()

    def get(self, chat: int | str) -> User | None:
        got = self._select("chat_id=?", int(chat))
        return got[0] if got else None

    def join(self, chat: int | str, name: str = "") -> User:
        chat = int(chat)
        self._insert(chat, name)
        self.store.db.execute("UPDATE bot_users SET active=1, name=COALESCE(NULLIF(?, ''), name) WHERE chat_id=?",
                              (name, chat))
        self.store.db.commit()
        user = self.get(chat)
        assert user is not None
        return user

    def update(self, chat: int | str, **fields) -> None:
        sets = ", ".join(f"{_COLS[k]}=?" for k in fields)
        vals = [int(v) if isinstance(v, bool) else v for v in fields.values()]
        self.store.db.execute(f"UPDATE bot_users SET {sets} WHERE chat_id=?", (*vals, int(chat)))
        self.store.db.commit()

    def deactivate(self, chat: int | str) -> None:
        self.update(chat, active=False)

    def set_location(self, chat: int, latitude: float, longitude: float, hromada_pcode: str | None = None) -> None:
        if not math.isfinite(latitude) or not math.isfinite(longitude) or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
            raise ValueError("invalid subscriber coordinates")
        self.update(chat, latitude=latitude, longitude=longitude,
                    h3_r10=h3.latlng_to_cell(latitude, longitude, 10), hromada_pcode=hromada_pcode)

    def subscribers(self) -> list[User]:
        return self._select("active=1 AND latitude IS NOT NULL AND longitude IS NOT NULL AND h3_r10 IS NOT NULL")

    def active(self) -> list[User]:
        return self._select("active=1")

    def admins(self) -> list[User]:
        return self._select("active=1 AND (role=? OR chat_id=?)", ADMIN, self.admin_chat)


def chat_name(chat: dict) -> str:
    if chat.get("username"):
        return "@" + chat["username"]
    return " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or chat.get("title") or ""
