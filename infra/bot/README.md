# Bot: local run with Docker Compose

Prerequisites:
- `~/.config/threatmap/threatmap.env` with `BOT_TOKEN=…` from @BotFather, plus `TG_API_ID`, `TG_API_HASH` and `TG_SESSION_STRING` for live channel reading. File mode 600, never committed.
- For the demo, the replay exports: run `python3 -I model/chernihiv/replay/build_inputs.py` once to create `app/threatmap/kb/data-samples/exports` from `data/telegram`.

```sh
cd infra/bot
docker compose build
docker compose --profile demo run --rm demo
docker compose up -d bot
docker compose logs -f bot
```

- `demo` replays the 16.01.2030 strike into the bot at 10× speed. Subscribers are whoever pressed /start in the bot.
- `bot` is the live mode: it reads monitoring channels and sends alerts.
- Do not run the live bot and another client on the same Telegram session at the same time: the session gets revoked (AUTH_KEY_DUPLICATED).
