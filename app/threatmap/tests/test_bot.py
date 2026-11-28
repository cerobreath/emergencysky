import asyncio

from threatmap.alert import alert_text
from threatmap.bot import RecordingSender, TelegramBot


def test_telegram_repeated_429_honours_retry_after_for_json_and_multipart(fake_clock):
    import httpx

    from threatmap.delivery import RateLimiter

    attempts = []

    async def run():
        bot = TelegramBot("[BOT_TOKEN]", "1")
        bot.limiter = RateLimiter(fake_clock, fake_clock.sleep)

        async def post(url, **kwargs):
            attempts.append(fake_clock())
            if len(attempts) <= 4:
                return httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 2}})
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 12}})

        bot.http.post = post
        try:
            assert await bot.send("test") == 12
            attempts.clear()
            assert await bot.send_photo(b"test", "caption") == 12
        finally:
            await bot.close()

    asyncio.run(run())
    assert len(attempts) == 5
    assert all(b - a >= 2 for a, b in zip(attempts, attempts[1:], strict=False))


def test_telegram_revisions_use_silent_media_and_caption_methods(track):
    calls = []

    async def run():
        bot = TelegramBot("[BOT_TOKEN]", "1")

        async def call(method, **params):
            calls.append((method, params))
            return {"message_id": 12}

        async def multipart(method, data, files):
            calls.append((method, data))
            return {"message_id": 12}

        bot._call, bot._call_multipart = call, multipart
        try:
            await bot.send_photo(b"test", alert_text(track), silent=False, chat=2)
            await bot.edit_photo(12, b"updated", alert_text(track), chat=2)
            await bot.edit_caption(12, "ended", chat=2)
        finally:
            await bot.close()

    asyncio.run(run())
    assert [name for name, _ in calls] == ["sendPhoto", "editMessageMedia", "editMessageCaption"]
    assert calls[0][1]["disable_notification"] == "false"
    assert all("disable_notification" not in params for _, params in calls[1:])
    assert all(params["message_id"] in (12, "12") for _, params in calls[1:])


def test_recording_sender_captures_alert_and_photo_markup(track):
    sender = RecordingSender()

    async def run():
        text = alert_text(track)
        await sender.send(text)
        await sender.send_photo(b"test-image", caption=text)

    asyncio.run(run())
    assert sender.sent[0]["markup"] is None and sender.sent[1]["markup"] is None


def test_live_warning_photo_has_no_galileo_button(track):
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
    assert "reply_markup" not in captured[0]
