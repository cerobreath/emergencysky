import asyncio
import json
from types import SimpleNamespace

import pytest

from threatmap.alert import alert_text
from threatmap.bot import RecordingSender, TelegramBot, galileo_reply, map_keyboard, warning_keyboard, warning_markup
from threatmap.warning import warning_event


def test_button_payload_contains_frame_and_reference(track):
    event = warning_event(track)
    button = warning_keyboard(event)["inline_keyboard"][0][0]
    assert button["text"] == "📡 Без інтернету (Galileo)"
    assert len(button["callback_data"].encode()) <= 64
    assert event["data"]["camf"]["camf_hex"] in button["callback_data"]
    reply = galileo_reply(button["callback_data"])
    assert reply.startswith("симуляція доставки Galileo EWSS\n")
    assert event["data"]["camf"]["bits"] in reply
    decoded_json = reply.split("CAMF (декодовано):\n", 1)[1].split("\nCAMF (122 біти):", 1)[0]
    assert json.loads(decoded_json) == event["data"]["camf"]["fields"]


def test_warning_button_keeps_existing_keyboard(track):
    original = map_keyboard("auto")
    updated = warning_markup(alert_text(track), original)
    assert updated["inline_keyboard"][:-1] == original["inline_keyboard"]
    assert len(original["inline_keyboard"]) == 1
    assert warning_markup("ordinary text", original) is original


def test_unknown_position_has_explicit_unavailable_reply(track):
    track.points.clear()
    markup = warning_markup(alert_text(track))
    reply = galileo_reply(markup["inline_keyboard"][0][0]["callback_data"])
    assert "симуляція доставки Galileo EWSS" in reply
    assert "Позиція цілі невідома" in reply


@pytest.mark.parametrize("payload", ["map:city", "galileo:bad", "galileo:0:ab", "galileo:0:" + "f" * 32])
def test_invalid_button_payload_is_rejected(payload):
    with pytest.raises(ValueError):
        galileo_reply(payload)


def test_recording_sender_captures_alert_and_photo_markup(track):
    sender = RecordingSender()

    async def run():
        text = alert_text(track)
        await sender.send(text)
        await sender.send_photo(b"test-image", caption=text)

    asyncio.run(run())
    assert sender.sent[0]["markup"] == sender.sent[1]["markup"]
    assert sender.sent[0]["markup"]["inline_keyboard"][0][0]["callback_data"].startswith("galileo:")


def test_live_send_and_callback_are_wired_without_map_handler(track):
    calls = []

    async def run():
        bot = TelegramBot("[BOT_TOKEN]", "1")

        async def fake_call(method, **params):
            calls.append((method, params))
            return {"message_id": 12}

        bot._call = fake_call
        try:
            await bot.send(alert_text(track))
            callback = calls[0][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
            users = SimpleNamespace(join=lambda *args: SimpleNamespace(chat_id=1))
            await bot._button({"id": "test-callback", "data": callback,
                               "message": {"message_id": 12, "chat": {"id": 1}}}, users, None)
        finally:
            await bot.close()

    asyncio.run(run())
    assert [method for method, params in calls] == ["sendMessage", "sendMessage", "answerCallbackQuery"]
    assert "симуляція доставки Galileo EWSS" in calls[1][1]["text"]
    assert calls[1][1]["reply_parameters"]["message_id"] == 12
    assert calls[1][1]["disable_notification"] is True
    assert calls[2][1]["callback_query_id"] == "test-callback"


def test_live_photo_attaches_button(track):
    captured = []

    async def run():
        bot = TelegramBot("[BOT_TOKEN]", "1")

        async def fake_multipart(method, data, files):
            captured.append(data)
            return {"message_id": 12}

        bot._call_multipart = fake_multipart
        try:
            await bot.send_photo(b"test-image", caption=alert_text(track))
        finally:
            await bot.close()

    asyncio.run(run())
    markup = json.loads(captured[0]["reply_markup"])
    assert markup["inline_keyboard"][0][0]["text"] == "📡 Без інтернету (Galileo)"
