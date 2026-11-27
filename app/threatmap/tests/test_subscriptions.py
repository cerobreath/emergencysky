import asyncio

from threatmap.bot import RecordingSender, SubscriptionFlow
from threatmap.hromadas import Hromadas
from threatmap.store import Store
from threatmap.users import Users


def test_start_location_hromada_pagination_and_settings():
    store = Store(":memory:")
    users = Users(store, 0)
    user = users.join(1)
    bot = RecordingSender()
    flow = SubscriptionFlow(bot, users)

    async def run():
        assert await flow.message({"text": "/start"}, user)
        assert bot.sent[0]["markup"]["keyboard"][0][0]["request_location"] is True
        assert len(bot.sent[1]["markup"]["inline_keyboard"]) == 9
        await flow.button("sub:page:1", user)
        assert "Назад" in bot.sent[-1]["markup"]["inline_keyboard"][-1][0]["text"]
        row = flow.hromadas.rows[0]
        await flow.button(f"sub:hromada:{row.pcode}", user)
        assert users.get(1).hromada_pcode == row.pcode
        assert users.get(1).latitude == row.latitude
        await flow.message({"location": {"latitude": 51.4941, "longitude": 31.29433}}, user)
        assert users.get(1).latitude == 51.4941
        assert users.get(1).hromada_pcode is not None
        await flow.button("sub:tier:direct", user)
        await flow.button("sub:quiet:night", user)
        assert users.get(1).sensitivity == "direct"
        assert users.get(1).quiet_start == "22:00"
        await flow.message({"text": "/settings quiet 23:15 06:45"}, user)
        assert users.get(1).quiet_start == "23:15"
        await flow.message({"text": "/settings quiet invalid 99:99"}, user)
        assert users.get(1).quiet_start == "23:15"
        assert bot.sent[-1]["text"].startswith("Формат:")
        await flow.message({"text": "/settings quiet off"}, user)
        assert users.get(1).quiet_start is None

    asyncio.run(run())
    store.db.close()


def test_all_hromadas_have_ukrainian_names_and_unique_pcodes():
    hromadas = Hromadas()
    assert len(hromadas.rows) == len(hromadas.by_pcode) == 57
    assert all(any("А" <= character <= "я" or character in "ІіЇїЄєҐґ" for character in row.name_uk)
               for row in hromadas.rows)
    assert hromadas.locate(0, 0) is None
