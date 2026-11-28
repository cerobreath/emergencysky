from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from .users import User, chat_name
from .delivery import RateLimiter
from .warning import WarningText, camf, camf_fields

log = logging.getLogger(__name__)
NOT_MODIFIED = "message is not modified"


MENU_BUTTONS = {"🗺 Область": "/map", "🏙 Чернігів": "/city", "📊 Статистика": "/stats", "💸 Витрати": "/cost"}
ADMIN_CMDS = frozenset({"/cost"})


def menu_keyboard(admin: bool = False) -> dict:
    b = list(MENU_BUTTONS)
    rows = [[{"text": b[0]}, {"text": b[1]}], [{"text": b[2]}] + ([{"text": b[3]}] if admin else [])]
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


MAP_VIEWS = {"auto": "🔁 Авто", "oblast": "🗺 Область", "city": "🏙 Чернігів"}
GALILEO_PREFIX = "galileo:"


def warning_keyboard(event: dict | None) -> dict:
    payload = "unknown"
    if event is not None:
        reference = int(datetime.fromisoformat(event["time"]).timestamp())
        payload = f"{reference}:{event['data']['camf']['camf_hex']}"
    return {"inline_keyboard": [[{"text": "📡 Без інтернету (Galileo)", "callback_data": GALILEO_PREFIX + payload}]]}


def warning_markup(text: str, markup: dict | None = None) -> dict | None:
    if not isinstance(text, WarningText):
        return markup
    buttons = warning_keyboard(text.warning)["inline_keyboard"]
    return {**(markup or {}), "inline_keyboard": [*(markup or {}).get("inline_keyboard", []), *buttons]}


def galileo_reply(callback_data: str) -> str:
    if not callback_data.startswith(GALILEO_PREFIX):
        raise ValueError("not a Galileo callback")
    payload = callback_data[len(GALILEO_PREFIX):]
    label = "симуляція доставки Galileo EWSS"
    if payload == "unknown":
        return f"{label}\nПозиція цілі невідома — CAMF недоступний."
    reference, frame_hex = payload.split(":", 1)
    if len(frame_hex) != 32:
        raise ValueError("invalid CAMF frame length")
    frame = bytes.fromhex(frame_hex)
    decoded = camf.decode(frame, reference_utc=datetime.fromtimestamp(int(reference), UTC))
    fields = json.dumps(camf_fields(decoded), ensure_ascii=False, indent=2)
    return f"{label}\nCAMF (декодовано):\n{fields}\nCAMF (122 біти):\n{camf.to_bitstring(frame)}"


def map_keyboard(view: str) -> dict:
    others = [{"text": t, "callback_data": f"map:{v}"} for v, t in MAP_VIEWS.items() if v != view]
    return {"inline_keyboard": [[{"text": "🔄 Обновить", "callback_data": f"map:{view}"}, *others]]}


@dataclass
class Photo:
    png: bytes
    file_id: str | None = None


@dataclass
class Animation:
    mp4: bytes
    file_id: str | None = None


class Sender:
    async def send(self, text: str, reply_to: int | None = None, silent: bool = False,
                   markup: dict | None = None) -> int | None:
        raise NotImplementedError

    async def edit(self, chat_msg_id: int, text: str) -> None:
        raise NotImplementedError

    async def send_photo(self, png: bytes, caption: str = "", silent: bool = True,
                         markup: dict | None = None) -> int | None:
        raise NotImplementedError

    async def edit_photo(self, chat_msg_id: int, png: bytes, caption: str = "", markup: dict | None = None) -> None:
        raise NotImplementedError

    async def send_animation(self, animation, caption="", silent=True, markup=None, chat=None):
        raise NotImplementedError

    async def edit_animation(self, chat_msg_id, animation, caption="", markup=None, chat=None):
        raise NotImplementedError


class SilentSender(Sender):
    async def send(self, text, reply_to=None, silent=False, markup=None):
        return None

    async def edit(self, chat_msg_id, text):
        return None

    async def send_photo(self, png, caption="", silent=True, markup=None):
        return None

    async def edit_photo(self, chat_msg_id, png, caption="", markup=None):
        return None

    async def send_animation(self, animation, caption="", silent=True, markup=None, chat=None):
        return None

    async def edit_animation(self, chat_msg_id, animation, caption="", markup=None, chat=None):
        return None


class RecordingSender(Sender):
    def __init__(self, on_delivery=None):
        self.sent: list[dict] = []
        self.on_delivery = on_delivery

    def _record(self, action, chat, text):
        if self.on_delivery:
            self.on_delivery(action, chat, text)

    async def send(self, text, reply_to=None, silent=False, markup=None, chat=None):
        self.sent.append({"text": text, "reply_to": reply_to, "silent": silent,
                          "markup": warning_markup(text, markup), "edits": [], "chat": chat})
        self._record("send", chat, text)
        return len(self.sent)

    async def edit(self, chat_msg_id, text, chat=None):
        self.sent[chat_msg_id - 1]["edits"].append(text)
        self._record("edit", chat, text)
        return True

    async def send_photo(self, png, caption="", silent=True, markup=None, chat=None):
        self.sent.append({"text": caption, "photo": len(png), "png": png, "silent": silent,
                          "markup": warning_markup(caption, markup), "edits": [], "chat": chat})
        self._record("send_photo", chat, caption)
        return len(self.sent)

    async def edit_photo(self, chat_msg_id, png, caption="", markup=None, chat=None):
        self.sent[chat_msg_id - 1]["edits"].append(caption)
        self.sent[chat_msg_id - 1]["png"] = png
        self.sent[chat_msg_id - 1]["markup"] = warning_markup(caption, markup)
        self._record("edit_photo", chat, caption)
        return True

    async def send_animation(self, animation, caption="", silent=True, markup=None, chat=None):
        animation = animation if isinstance(animation, Animation) else Animation(animation)
        self.sent.append({"text": caption, "animation": animation.mp4, "silent": silent,
                          "markup": warning_markup(caption, markup), "edits": [], "chat": chat})
        self._record("send_animation", chat, caption)
        return len(self.sent)

    async def edit_animation(self, chat_msg_id, animation, caption="", markup=None, chat=None):
        animation = animation if isinstance(animation, Animation) else Animation(animation)
        message = self.sent[chat_msg_id - 1]
        message["animation"] = animation.mp4
        message["edits"].append(caption)
        message["markup"] = warning_markup(caption, markup)
        self._record("edit_animation", chat, caption)
        return True

    async def edit_caption(self, chat_msg_id, text, markup=None, chat=None):
        self.sent[chat_msg_id - 1]["edits"].append(text)
        self.sent[chat_msg_id - 1]["markup"] = warning_markup(text, markup)
        self._record("edit_caption", chat, text)
        return True


class Broadcast(Sender):
    def __init__(self, bot: TelegramBot, users=None, admins: bool = False):
        self.bot, self.users, self.admins = bot, users, admins
        self.copies: dict[int, dict[int, int]] = {}

    async def send(self, text, reply_to=None, silent=False, markup=None):
        parent = self.copies.get(reply_to, {}) if reply_to else {}
        ids = {}
        for u in (self.users.admins() if self.admins else self.users.active()):
            mid = await self.bot.send(text, reply_to=parent.get(u.chat_id), silent=silent, markup=markup,
                                      chat=u.chat_id)
            if mid:
                ids[u.chat_id] = mid
        if not ids:
            return None
        n = len(self.copies) + 1
        self.copies[n] = ids
        return n

    async def edit(self, chat_msg_id, text):
        for chat, mid in self.copies.get(chat_msg_id, {}).items():
            await self.bot.edit(mid, text, chat=chat)


def _log_failure(method: str, description: str | None) -> None:
    if NOT_MODIFIED in (description or ""):
        log.debug("bot %s: %s", method, description)
    else:
        log.error("bot %s failed: %s", method, description)


def _largest(res: dict) -> str | None:
    sizes = res.get("photo") or []
    return sizes[-1]["file_id"] if sizes else None


class TelegramBot(Sender):
    def __init__(self, token: str, chat_id: str, timeout: float = 10.0):
        self.base = f"https://api.telegram.org/bot{token}"
        self.chat_id = chat_id
        self.http = httpx.AsyncClient(timeout=timeout)
        self._offset = 0
        self.limiter = RateLimiter()
        self.subscriptions = None
        self.on_forbidden: Callable[[int | str], None] | None = None

    def _failed(self, method: str, status: int, data: dict, chat) -> None:
        if status != 403:
            _log_failure(method, data.get("description"))
            return
        log.info("bot %s: chat %s: %s", method, chat, data.get("description"))
        if chat is not None and self.on_forbidden:
            self.on_forbidden(chat)

    async def _call(self, method: str, http_timeout: float | None = None, **params) -> dict:
        attempt = 0
        while attempt < 3:
            try:
                if method.startswith(("send", "edit")):
                    await self.limiter.acquire(int(params.get("chat_id", self.chat_id)))
                kw = {"timeout": http_timeout} if http_timeout else {}
                r = await self.http.post(f"{self.base}/{method}", json=params, **kw)
                data = r.json()
                if data.get("ok"):
                    return data["result"]
                if r.status_code == 429:
                    self.limiter.defer(data.get("parameters", {}).get("retry_after", 1))
                    if not method.startswith(("send", "edit")):
                        await self.limiter.sleep(data.get("parameters", {}).get("retry_after", 1))
                    continue
                if NOT_MODIFIED in data.get("description", ""):
                    return {"not_modified": True}
                self._failed(method, r.status_code, data, params.get("chat_id"))
                return {}
            except (httpx.HTTPError, ValueError) as error:
                attempt += 1
                log.warning("bot %s network error (%s), retry %d", method, type(error).__name__, attempt)
                await asyncio.sleep(0.5 * (attempt + 1))
        return {}

    async def _call_multipart(self, method: str, data: dict, files: dict) -> dict:
        attempt = 0
        while attempt < 3:
            try:
                await self.limiter.acquire(int(data.get("chat_id", self.chat_id)))
                r = await self.http.post(f"{self.base}/{method}", data=data, files=files or None)
                res = r.json()
                if res.get("ok"):
                    return res["result"]
                if r.status_code == 429:
                    self.limiter.defer(res.get("parameters", {}).get("retry_after", 1))
                    continue
                if NOT_MODIFIED in res.get("description", ""):
                    return {"not_modified": True}
                self._failed(method, r.status_code, res, data.get("chat_id"))
                return {}
            except (httpx.HTTPError, ValueError) as error:
                attempt += 1
                log.warning("bot %s network error (%s), retry %d", method, type(error).__name__, attempt)
                await asyncio.sleep(0.5 * (attempt + 1))
        return {}

    async def send_photo(self, png, caption="", silent=True, markup=None, chat=None):
        photo = png if isinstance(png, Photo) else Photo(png)
        markup = warning_markup(caption, markup)
        data = {"chat_id": str(chat or self.chat_id), "caption": caption[:1024],
                "disable_notification": str(silent).lower()}
        if markup:
            data["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        files = {}
        if photo.file_id:
            data["photo"] = photo.file_id
        else:
            files["photo"] = ("map.png", photo.png, "image/png")
        res = await self._call_multipart("sendPhoto", data, files)
        photo.file_id = photo.file_id or _largest(res)
        return res.get("message_id")

    async def edit_caption(self, chat_msg_id, text, markup=None, chat=None):
        params = {"chat_id": chat or self.chat_id, "message_id": chat_msg_id, "caption": text[:1024]}
        markup = warning_markup(text, markup)
        params["reply_markup"] = markup or {"inline_keyboard": []}
        return bool(await self._call("editMessageCaption", **params))

    async def edit_photo(self, chat_msg_id, png, caption="", markup=None, chat=None):
        photo = png if isinstance(png, Photo) else Photo(png)
        markup = warning_markup(caption, markup)
        media = {"type": "photo", "media": photo.file_id or "attach://map", "caption": caption[:1024]}
        data = {"chat_id": str(chat or self.chat_id), "message_id": str(chat_msg_id),
                "media": json.dumps(media, ensure_ascii=False)}
        if markup:
            data["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        files = {} if photo.file_id else {"map": ("map.png", photo.png, "image/png")}
        res = await self._call_multipart("editMessageMedia", data, files)
        photo.file_id = photo.file_id or _largest(res)
        return bool(res)

    async def send_animation(self, animation, caption="", silent=True, markup=None, chat=None):
        animation = animation if isinstance(animation, Animation) else Animation(animation)
        markup = warning_markup(caption, markup)
        data = {"chat_id": str(chat or self.chat_id), "caption": caption[:1024],
                "disable_notification": str(silent).lower()}
        if markup:
            data["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        files = {}
        if animation.file_id:
            data["animation"] = animation.file_id
        else:
            files["animation"] = ("alert.mp4", animation.mp4, "video/mp4")
        result = await self._call_multipart("sendAnimation", data, files)
        animation.file_id = animation.file_id or result.get("animation", {}).get("file_id")
        return result.get("message_id")

    async def edit_animation(self, chat_msg_id, animation, caption="", markup=None, chat=None):
        animation = animation if isinstance(animation, Animation) else Animation(animation)
        markup = warning_markup(caption, markup)
        media = {"type": "animation", "media": animation.file_id or "attach://animation", "caption": caption[:1024]}
        data = {"chat_id": str(chat or self.chat_id), "message_id": str(chat_msg_id),
                "media": json.dumps(media, ensure_ascii=False)}
        if markup:
            data["reply_markup"] = json.dumps(markup, ensure_ascii=False)
        files = {} if animation.file_id else {"animation": ("alert.mp4", animation.mp4, "video/mp4")}
        result = await self._call_multipart("editMessageMedia", data, files)
        animation.file_id = animation.file_id or result.get("animation", {}).get("file_id")
        return bool(result)

    async def delete(self, chat_msg_id: int, chat=None) -> bool:
        return bool(await self._call("deleteMessage", chat_id=chat or self.chat_id, message_id=chat_msg_id))

    async def send(self, text, reply_to=None, silent=False, markup=None, chat=None):
        params = {"chat_id": chat or self.chat_id, "text": text, "disable_notification": silent}
        markup = warning_markup(text, markup)
        if markup:
            params["reply_markup"] = markup
        if reply_to:
            params["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        res = await self._call("sendMessage", **params)
        return res.get("message_id")

    async def edit(self, chat_msg_id, text, chat=None):
        await self._call("editMessageText", chat_id=chat or self.chat_id, message_id=chat_msg_id, text=text)

    async def set_commands(self, commands: list[tuple[str, str]], chat=None) -> None:
        scope = {"type": "chat", "chat_id": chat} if chat else {"type": "default"}
        await self._call("setMyCommands", commands=[{"command": c, "description": d} for c, d in commands],
                         scope=scope)

    async def chat_action(self, action: str, chat=None) -> None:
        await self._call("sendChatAction", chat_id=chat or self.chat_id, action=action)

    async def poll_commands(self, handlers: dict[str, Callable[[str, User], Awaitable | str | tuple | None]],
                            users, photo_cmds: frozenset[str] = frozenset({"/map", "/city"}),
                            on_button: Callable[[str, int, User], Awaitable[None]] | None = None,
                            fallback: Callable[[User], Awaitable | str | tuple | None] | None = None) -> None:
        self.subscriptions = self.subscriptions or SubscriptionFlow(self, users)
        while True:
            updates = await self._call("getUpdates", http_timeout=45, offset=self._offset, timeout=30,
                                       allowed_updates=["message", "callback_query"])
            for u in updates or []:
                self._offset = u["update_id"] + 1
                if "callback_query" in u:
                    await self._button(u["callback_query"], users, on_button)
                    continue
                msg = u.get("message") or {}
                text = (msg.get("text") or "").strip()
                chat = msg.get("chat") or {}
                if "id" not in chat or (not text and "location" not in msg):
                    continue
                user = users.join(chat["id"], chat_name(chat))
                if await self.subscriptions.message(msg, user):
                    continue
                parts = text.split(maxsplit=1)
                cmd = parts[0].split("@")[0] if parts else ""
                arg = parts[1] if len(parts) > 1 else ""
                if text in MENU_BUTTONS:
                    cmd, arg = MENU_BUTTONS[text], ""
                h = handlers.get(cmd) if user.admin or cmd not in ADMIN_CMDS else None
                if not h:
                    out = fallback(user) if fallback else None
                    if asyncio.iscoroutine(out):
                        out = await out
                    await self._reply(out, user.chat_id)
                    continue
                await self.chat_action("upload_photo" if cmd in photo_cmds else "typing", user.chat_id)
                try:
                    out = h(arg, user)
                    if asyncio.iscoroutine(out):
                        out = await out
                except Exception:
                    log.exception("command %s failed", cmd)
                    out = f"⚠️ {cmd}: помилка, подробиці в лозі" if user.admin else "⚠️ Не вийшло, спробуйте ще раз"
                await self._reply(out, user.chat_id)
            if not updates:
                await asyncio.sleep(1)

    async def _reply(self, out, chat) -> None:
        if isinstance(out, tuple) and isinstance(out[0], (bytes, Photo)):
            await self.send_photo(out[0], out[1], silent=True, markup=out[2] if len(out) > 2 else None, chat=chat)
        elif isinstance(out, tuple):
            await self.send(out[0], silent=True, markup=out[1], chat=chat)
        elif out:
            await self.send(out, silent=True, chat=chat)

    async def _button(self, cq: dict, users, on_button) -> None:
        msg = cq.get("message") or {}
        chat = msg.get("chat") or {}
        data = cq.get("data") or ""
        galileo = data.startswith(GALILEO_PREFIX)
        subscription = data.startswith("sub:")
        if "id" not in chat or (not galileo and not subscription and not on_button):
            return
        user = users.join(chat["id"], chat_name(chat))
        text = ""
        try:
            if galileo:
                await self.send(galileo_reply(data), reply_to=msg["message_id"], silent=True, chat=user.chat_id)
            elif subscription:
                self.subscriptions = self.subscriptions or SubscriptionFlow(self, users)
                await self.subscriptions.button(data, user)
            else:
                await on_button(data, msg["message_id"], user)
        except Exception:
            log.exception("button %s failed", cq.get("data"))
            text = "Помилка, спробуйте ще раз"
        await self._call("answerCallbackQuery", callback_query_id=cq["id"], text=text)

    async def close(self) -> None:
        await self.http.aclose()


class SubscriptionFlow:
    PAGE_SIZE = 8
    TIERS = {"sensitive": "Чутливий", "standard": "Стандарт", "direct": "Тільки пряма загроза"}

    def __init__(self, bot, users, hromadas=None):
        from .hromadas import Hromadas

        self.bot, self.users = bot, users
        self.hromadas = hromadas or Hromadas()

    def location_keyboard(self):
        return {"keyboard": [[{"text": "📍 Поділитися місцем", "request_location": True}],
                             [{"text": "/settings"}]], "resize_keyboard": True}

    def hromada_keyboard(self, page: int = 0):
        pages = max(1, (len(self.hromadas.rows) + self.PAGE_SIZE - 1) // self.PAGE_SIZE)
        page = min(max(page, 0), pages - 1)
        rows = [[{"text": row.name_uk, "callback_data": f"sub:hromada:{row.pcode}"}]
                for row in self.hromadas.rows[page * self.PAGE_SIZE:(page + 1) * self.PAGE_SIZE]]
        navigation = []
        if page > 0:
            navigation.append({"text": "← Назад", "callback_data": f"sub:page:{page - 1}"})
        if page + 1 < pages:
            navigation.append({"text": "Далі →", "callback_data": f"sub:page:{page + 1}"})
        return {"inline_keyboard": [*rows, *([navigation] if navigation else [])]}

    async def settings(self, user: User):
        user = self.users.get(user.chat_id)
        quiet = f"{user.quiet_start}–{user.quiet_end}" if user.quiet_start else "вимкнено"
        text = (f"Чутливість: {self.TIERS[user.sensitivity]}. Тихі години (Київ): {quiet}.\n"
                "Власні години: /settings quiet 22:00 07:00\n"
                "Тихі години пропускають лише загрозу за твоїм правилом з ETA до 10 хв.")
        buttons = [[{"text": name, "callback_data": f"sub:tier:{tier}"}] for tier, name in self.TIERS.items()]
        buttons.extend([[{"text": "Тихо 22:00–07:00", "callback_data": "sub:quiet:night"},
                         {"text": "Без тихих годин", "callback_data": "sub:quiet:off"}],
                        [{"text": "Змінити місце", "callback_data": "sub:page:0"}]])
        await self.bot.send(text, silent=True, markup={"inline_keyboard": buttons}, chat=user.chat_id)

    async def message(self, message: dict, user: User) -> bool:
        from .risk import parse_quiet_time

        if "location" in message:
            location = message["location"]
            lat, lon = location["latitude"], location["longitude"]
            self.users.set_location(user.chat_id, lat, lon, self.hromadas.locate(lat, lon))
            await self.bot.send("Місце збережено. Сповіщення надходитимуть для твоєї адреси.",
                                silent=True, chat=user.chat_id)
            await self.settings(user)
            return True
        parts = (message.get("text") or "").strip().split()
        command = parts[0].split("@")[0] if parts else ""
        if command == "/start":
            await self.bot.send("Обери місце для адресних сповіщень: поділися геолокацією або обери громаду нижче.",
                                silent=True, markup=self.location_keyboard(), chat=user.chat_id)
            await self.bot.send("Обери громаду. Її центр буде приблизним місцем для сповіщень.",
                                silent=True, markup=self.hromada_keyboard(), chat=user.chat_id)
            return True
        if command != "/settings":
            return False
        try:
            if len(parts) == 2 and parts[1] in self.TIERS:
                self.users.update(user.chat_id, sensitivity=parts[1])
            elif len(parts) == 3 and parts[1:] == ["quiet", "off"]:
                self.users.update(user.chat_id, quiet_start=None, quiet_end=None)
            elif len(parts) == 4 and parts[1] == "quiet":
                start, end = parse_quiet_time(parts[2]), parse_quiet_time(parts[3])
                if start == end:
                    raise ValueError("equal quiet times")
                self.users.update(user.chat_id, quiet_start=parts[2], quiet_end=parts[3])
            elif len(parts) != 1:
                raise ValueError("unknown setting")
        except ValueError:
            await self.bot.send("Формат: /settings quiet 22:00 07:00 або /settings quiet off.",
                                silent=True, chat=user.chat_id)
            return True
        await self.settings(user)
        return True

    async def button(self, data: str, user: User):
        _, kind, value = data.split(":", 2)
        if kind == "page":
            await self.bot.send("Обери громаду (приблизне місце — центр громади):", silent=True,
                                markup=self.hromada_keyboard(int(value)), chat=user.chat_id)
            return
        if kind == "hromada":
            row = self.hromadas.by_pcode[value]
            self.users.set_location(user.chat_id, row.latitude, row.longitude, row.pcode)
            await self.bot.send(f"Збережено: {row.name_uk} громада. Використовується її приблизний центр.",
                                silent=True, chat=user.chat_id)
        elif kind == "tier" and value in self.TIERS:
            self.users.update(user.chat_id, sensitivity=value)
        elif kind == "quiet" and value in ("night", "off"):
            self.users.update(user.chat_id, quiet_start="22:00" if value == "night" else None,
                              quiet_end="07:00" if value == "night" else None)
        else:
            raise ValueError("unknown subscription action")
        await self.settings(user)
